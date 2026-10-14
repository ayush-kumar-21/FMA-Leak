// dp-bound: an LLVM pass that checks the signed-error criterion on tagged expressions.
//
//   A floating-point transformation preserves a Mironov-form eps-DP proof iff it does not
//   increase the per-operation rounding error of any step the proof bounds.
//
// The source tags an expression with DP_BOUND(e) (src/dp_bound.h), a call to
// __dp_bound(e, id). The pass takes two snapshots of the arithmetic that produces `e`:
//   early  (pipeline start)  -- the arithmetic as the source wrote it
//   late   (optimizer last)  -- the arithmetic the optimizer is about to hand to the backend
// and gives one verdict per tag. Design: docs/71-llvm-pass-design.md.
//
// Verdicts (kind: reason)
//   note   contraction        a fused multiply-add replaced fmul+fadd: removes a rounding (safe)
//   warn   libm               a libm call: not guaranteed correctly rounded (the proof needs it)
//   error  reassociation      a reassoc/fast-flagged op, or a vectorised reduction
//   error  approx-libm        an afn-flagged op or libm call (approximate function)
//   error  double-rounding    an fptrunc of a result computed in a wider type
//   error  lost-tag           the tag reached the early snapshot but not the late one
//   error  unmodelled         DP_BOUND_OPS(e, n): the source rounds more than the n times the proof models
//
// The calls are removed at the end of the late pass, so the backend sees the real arithmetic.

#include "llvm/ADT/DenseMap.h"
#include "llvm/ADT/DenseSet.h"
#include "llvm/ADT/SmallVector.h"
#include "llvm/ADT/StringRef.h"
#include "llvm/IR/DebugLoc.h"
#include "llvm/IR/Function.h"
#include "llvm/IR/IRBuilder.h"
#include "llvm/IR/InstIterator.h"
#include "llvm/IR/Instructions.h"
#include "llvm/IR/IntrinsicInst.h"
#include "llvm/IR/Module.h"
#include "llvm/IR/PassManager.h"
#include "llvm/Passes/PassBuilder.h"
#include "llvm/Plugins/PassPlugin.h"
#include "llvm/Support/raw_ostream.h"

#include <map>
#include <set>
#include <string>

using namespace llvm;

namespace {

constexpr const char *kMarker = "__dp_bound";
constexpr const char *kMarkerOps = "__dp_bound_ops";

struct Snapshot {
  std::string Fn;
  unsigned Line = 0;
  int ModelledOps = -1;          // from DP_BOUND_OPS, -1 when not given
  unsigned FAdd = 0, FSub = 0, FMul = 0, FDiv = 0, FPTrunc = 0;
  unsigned Fma = 0, FmaAdd = 0;  // llvm.fma, llvm.fmuladd
  unsigned VecFP = 0, Reduce = 0;
  unsigned Phi = 0;
  bool Reassoc = false, ReassocChain = false, Afn = false, Contract = false;
  bool DoubleRounding = false;
  std::set<std::string> Libm;
  std::set<std::string> Types;
  // Roundings as the source states them: a fmuladd came from a*b+c, which the proof rounds twice.
  unsigned sourceRoundings() const {
    return FAdd + FSub + FMul + FDiv + FPTrunc + Fma + 2 * FmaAdd;
  }
};

struct Tag {
  Snapshot Early;
  bool Seen = false;
};

// One compile = one module, so plain statics carry the early snapshot to the late pass.
std::map<int, Tag> &tags() {
  static std::map<int, Tag> T;
  return T;
}

bool isMarker(const CallBase *C, int *Id, int *Ops) {
  const Function *F = C->getCalledFunction();
  if (!F) return false;
  StringRef N = F->getName();
  bool Plain = N == kMarker, WithOps = N == kMarkerOps;
  if (!Plain && !WithOps) return false;
  if (C->arg_size() < 2) return false;
  auto *CI = dyn_cast<ConstantInt>(C->getArgOperand(1));
  if (!CI) return false;
  *Id = (int)CI->getSExtValue();
  *Ops = -1;
  if (WithOps) {
    if (C->arg_size() < 3) return false;
    auto *OI = dyn_cast<ConstantInt>(C->getArgOperand(2));
    if (!OI) return false;
    *Ops = (int)OI->getSExtValue();
  }
  return true;
}

bool isLibm(StringRef N) {
  static const char *Names[] = {"log", "logf", "log2", "log10", "exp", "exp2", "pow", "sin", "cos", "tan",
                                "atan", "atan2", "sqrt", "cbrt", "log1p", "expm1", "tanh", "sinh", "cosh"};
  for (const char *M : Names)
    if (N == M) return true;
  return false;
}

// Intrinsic -> libm family name, for llvm.log.f64 and friends.
std::string libmOf(const CallBase *C) {
  const Function *F = C->getCalledFunction();
  if (!F) return "";
  if (auto *II = dyn_cast<IntrinsicInst>(C)) {
    switch (II->getIntrinsicID()) {
    case Intrinsic::log: return "log";
    case Intrinsic::log2: return "log2";
    case Intrinsic::log10: return "log10";
    case Intrinsic::exp: return "exp";
    case Intrinsic::exp2: return "exp2";
    case Intrinsic::pow: return "pow";
    case Intrinsic::sin: return "sin";
    case Intrinsic::cos: return "cos";
    default: return "";
    }
  }
  return isLibm(F->getName()) ? F->getName().str() : "";
}

std::string libmOf(const CallBase *C);

void noteFlags(Snapshot &S, const Instruction *I) {
  if (!isa<FPMathOperator>(I)) return;
  FastMathFlags F = I->getFastMathFlags();
  if (F.allowReassoc()) {
    S.Reassoc = true;
    // Reassociation needs something to regroup: an add feeding an add, or a multiply feeding a multiply,
    // or a reduction recurrence through a phi. `cf + sl*ln(U)` has neither, so the flag is inert there.
    unsigned Op = I->getOpcode();
    if (Op == Instruction::FAdd || Op == Instruction::FMul || Op == Instruction::FSub)
      for (const Value *V : I->operands()) {
        auto *D = dyn_cast<Instruction>(V);
        if (D && (D->getOpcode() == Op || D->getOpcode() == Instruction::PHI)) S.ReassocChain = true;
      }
  }
  // afn on arithmetic or on fma is not a libm approximation; on a libm call it is
  if (F.approxFunc())
    if (auto *C = dyn_cast<CallBase>(I))
      if (!libmOf(C).empty()) S.Afn = true;
  if (F.allowContract()) S.Contract = true;
}

// A value computed in a type wider than the one it is truncated to, by a real operation (not a plain
// load or extension): the classic double rounding.
bool wideComputation(const Value *V, const Type *Dest, unsigned Depth = 0) {
  if (Depth > 4) return false;
  const Instruction *I = dyn_cast<Instruction>(V);
  if (!I) return false;
  Type *T = I->getType()->getScalarType();
  if (!T->isFloatingPointTy() || T->getPrimitiveSizeInBits() <= Dest->getScalarType()->getPrimitiveSizeInBits())
    return false;
  switch (I->getOpcode()) {
  case Instruction::FAdd: case Instruction::FSub: case Instruction::FMul: case Instruction::FDiv:
    return true;
  case Instruction::FPExt:
    return false;  // a widening alone rounds nothing
  default:
    return false;
  }
}

// Walk the arithmetic that produces V, stopping at anything that is not floating-point arithmetic.
void walk(const Value *V, Snapshot &S, DenseSet<const Value *> &Seen) {
  if (!Seen.insert(V).second) return;
  const Instruction *I = dyn_cast<Instruction>(V);
  if (!I) return;
  Type *Ty = I->getType();
  if (Ty->getScalarType()->isFloatingPointTy()) {
    if (Ty->getScalarType()->isDoubleTy()) S.Types.insert("double");
    else if (Ty->getScalarType()->isFloatTy()) S.Types.insert("float");
    else if (Ty->getScalarType()->isX86_FP80Ty()) S.Types.insert("x87");
    else S.Types.insert("fp");
  }
  switch (I->getOpcode()) {
  case Instruction::FAdd: S.FAdd++; break;
  case Instruction::FSub: S.FSub++; break;
  case Instruction::FMul: S.FMul++; break;
  case Instruction::FDiv: S.FDiv++; break;
  case Instruction::FNeg: break;
  case Instruction::FPTrunc:
    S.FPTrunc++;
    if (wideComputation(I->getOperand(0), I->getType())) S.DoubleRounding = true;
    break;
  case Instruction::FPExt: case Instruction::PHI: case Instruction::Select:
  case Instruction::ShuffleVector: case Instruction::ExtractElement: case Instruction::InsertElement:
    if (I->getOpcode() == Instruction::PHI) S.Phi++;
    break;
  case Instruction::Call: {
    auto *C = cast<CallBase>(I);
    int Id, Ops;
    if (isMarker(C, &Id, &Ops)) { walk(C->getArgOperand(0), S, Seen); return; }  // a nested tag is transparent
    if (auto *II = dyn_cast<IntrinsicInst>(C)) {
      switch (II->getIntrinsicID()) {
      case Intrinsic::fma: S.Fma++; break;
      case Intrinsic::fmuladd: S.FmaAdd++; break;
      case Intrinsic::vector_reduce_fadd: case Intrinsic::vector_reduce_fmul: S.Reduce++; break;
      case Intrinsic::fabs: case Intrinsic::copysign: case Intrinsic::minnum: case Intrinsic::maxnum:
        break;
      default: {
        std::string L = libmOf(C);
        if (!L.empty()) S.Libm.insert(L);
      }
      }
    } else {
      std::string L = libmOf(C);
      if (!L.empty()) S.Libm.insert(L);
      else return;  // an opaque call (e.g. the correctly-rounded ln): a leaf, its internals are not ours
    }
    break;
  }
  default:
    if (!Ty->getScalarType()->isFloatingPointTy()) return;  // loads of memory, integer ops: not arithmetic
    break;
  }
  if (isa<VectorType>(Ty) && Ty->getScalarType()->isFloatingPointTy() &&
      (I->getOpcode() == Instruction::FAdd || I->getOpcode() == Instruction::FMul || I->getOpcode() == Instruction::FSub))
    S.VecFP++;
  noteFlags(S, I);
  // Stop at memory and arguments; follow everything else back through its operands.
  if (isa<LoadInst>(I)) return;
  for (const Value *Op : I->operands())
    if (Op->getType()->getScalarType()->isFloatingPointTy() || isa<Instruction>(Op))
      walk(Op, S, Seen);
}

std::string where(const Snapshot &S) {
  return S.Fn + (S.Line ? ":" + std::to_string(S.Line) : "");
}

void report(Module &M, const char *Kind, int Id, const Snapshot &S, const std::string &Reason) {
  std::string Msg = "dp-bound " + std::string(Kind) + " [tag " + std::to_string(Id) + " in " + where(S) + "]: " + Reason;
  // Written to stderr in a fixed shape so tests can match it; errors also fail the compile.
  // One report per (kind, tag, reason): inlining copies the same arithmetic into several functions.
  static std::set<std::string> Done;
  if (!Done.insert(std::string(Kind) + std::to_string(Id) + Reason).second) return;
  errs() << Msg << "\n";
  if (StringRef(Kind) == "error") M.getContext().emitError(Msg);
}

void snapshotModule(Module &M, bool Late, std::vector<CallInst *> &Strip) {
  std::map<int, unsigned> SeenNow;
  for (Function &F : M) {
    if (F.isDeclaration()) continue;
    for (Instruction &I : instructions(F)) {
      auto *C = dyn_cast<CallInst>(&I);
      if (!C) continue;
      int Id, Ops;
      if (!isMarker(C, &Id, &Ops)) continue;
      Snapshot S;
      S.Fn = F.getName().str();
      S.ModelledOps = Ops;
      if (const DebugLoc &DL = C->getDebugLoc()) S.Line = DL.getLine();
      DenseSet<const Value *> Seen;
      walk(C->getArgOperand(0), S, Seen);
      if (!Late) {
        Tag &T = tags()[Id];
        if (!T.Seen) { T.Early = S; T.Seen = true; }
        continue;
      }
      SeenNow[Id]++;
      auto It = tags().find(Id);
      const Snapshot *E = It != tags().end() && It->second.Seen ? &It->second.Early : nullptr;
      if (E) {
        if (E->ModelledOps >= 0 && (int)E->sourceRoundings() > E->ModelledOps)
          report(M, "error", Id, *E, "unmodelled: the source rounds " + std::to_string(E->sourceRoundings()) +
                 " times here, the proof models " + std::to_string(E->ModelledOps));
      }
      bool Flagged = false;
      auto either = [&](bool Early, bool Now) { return (E && Early) || Now; };
      if (either(E ? E->ReassocChain : false, S.ReassocChain) || S.VecFP || S.Reduce) {
        Flagged = true;
        report(M, "error", Id, S, std::string("reassociation: ") +
               (S.Reduce ? "vectorised reduction" : S.VecFP ? "vectorised FP arithmetic" : "reassoc-flagged chain of operations"));
      } else if (either(E ? E->Reassoc : false, S.Reassoc)) {
        report(M, "note", Id, S, "reassociation: permitted by fast-math, but there is nothing to regroup here (inert)");
      }
      if (either(E ? E->Afn : false, S.Afn)) {
        Flagged = true;
        report(M, "error", Id, S, "approx-libm: an approximate-function (afn) operation");
      }
      if (either(E ? E->DoubleRounding : false, S.DoubleRounding)) {
        Flagged = true;
        report(M, "error", Id, S, "double-rounding: a result computed in a wider type is rounded again to a narrower one");
      }
      for (const std::string &L : S.Libm)
        report(M, "warn", Id, S, "libm: call to " + L + "; the proof needs a correctly rounded log, libm does not promise one");
      unsigned FusedNow = S.Fma + S.FmaAdd, FusedBefore = E ? E->Fma : 0;
      if (FusedNow > FusedBefore)
        report(M, "note", Id, S, "contraction: " + std::to_string(FusedNow - FusedBefore) +
               " fused multiply-add replaces a multiply and an add, removing a rounding (error-decreasing, safe)");
      else if (!Flagged && (S.Contract || (E && E->Contract)))
        report(M, "note", Id, S, "contraction: permitted by -ffp-contract=fast; the backend may fuse (error-decreasing, safe)");
      Strip.push_back(C);
    }
  }
  if (Late) {
    for (auto &KV : tags())
      if (KV.second.Seen && !SeenNow.count(KV.first))
        report(M, "error", KV.first, KV.second.Early, "lost-tag: the tag was in the source but the optimizer removed it");
    tags().clear();
  }
}

struct EarlyPass : PassInfoMixin<EarlyPass> {
  PreservedAnalyses run(Module &M, ModuleAnalysisManager &) {
    std::vector<CallInst *> Unused;
    snapshotModule(M, false, Unused);
    return PreservedAnalyses::all();
  }
  static bool isRequired() { return true; }
};

struct LatePass : PassInfoMixin<LatePass> {
  PreservedAnalyses run(Module &M, ModuleAnalysisManager &) {
    std::vector<CallInst *> Strip;
    snapshotModule(M, true, Strip);
    // The tag is bookkeeping, not arithmetic: remove it so the backend sees the real expression.
    for (CallInst *C : Strip) {
      C->replaceAllUsesWith(C->getArgOperand(0));
      C->eraseFromParent();
    }
    return Strip.empty() ? PreservedAnalyses::all() : PreservedAnalyses::none();
  }
  static bool isRequired() { return true; }
};

}  // namespace

extern "C" LLVM_ATTRIBUTE_WEAK PassPluginLibraryInfo llvmGetPassPluginInfo() {
  return {LLVM_PLUGIN_API_VERSION, "dp-bound", "0.1", [](PassBuilder &PB) {
            PB.registerPipelineStartEPCallback(
                [](ModulePassManager &MPM, OptimizationLevel) { MPM.addPass(EarlyPass()); });
            PB.registerOptimizerLastEPCallback(
                [](ModulePassManager &MPM, OptimizationLevel, ThinOrFullLTOPhase) { MPM.addPass(LatePass()); });
          }};
}
