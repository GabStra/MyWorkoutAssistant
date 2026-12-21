"""Owned process entry point for the observed trajectory solver."""

import os
from pathlib import Path
import pickle
import sys
from time import monotonic

from exercise_motion_pkg.coupled_solver_execution import SolverEvidence
from exercise_motion_pkg.solver_result_cache import atomic_pickle


def _main():
    if sys.stdin.buffer.readline() != b"go\n":
        raise RuntimeError("solver worker ownership gate not released")
    directory = Path(sys.argv[1])
    import faulthandler
    deadline = float(sys.argv[2])
    remaining = deadline-monotonic()
    if remaining <= 0:
        raise TimeoutError("deadline before worker initialization")
    with (directory / "stack.log").open("w") as stack:
        # Windows access violations coincided with incomplete asynchronous
        # watchdog dumps. Keep native-fault logging and the supervisor's
        # absolute deadline, without that secondary asynchronous stack walk.
        watchdog = os.name != "nt"
        faulthandler.enable(file=stack)
        if watchdog:
            faulthandler.dump_traceback_later(max(.001, remaining*.9), file=stack)
        try:
            evidence = SolverEvidence(directory)
            evidence.event("worker_stack_diagnostics", asyncWatchdog=watchdog, nativeFaults=True)
            with evidence.phase("worker_import_and_input"):
                with (directory / "request.pkl").open("rb") as stream:
                    problem, initial, bounds, saved_deadline, subdivisions, *options = pickle.load(stream)
                if saved_deadline != deadline:
                    raise ValueError("solver request deadline mismatch")
                if options not in ([], [True]):
                    raise ValueError("unsupported observed solver options")
                from exercise_motion_pkg.coupled_trajectory_initialization import _solve_observed_trajectory_in_process
            result = _solve_observed_trajectory_in_process(
                problem, initial, bounds, deadline, subdivisions=subdivisions,
                evidence=evidence, **({"coarse_seed": True} if options else {}))
            from exercise_motion_pkg.solver_result_cache import loaded_module_hashes
            result = (result[0], result[1],
                      dict(result[2], solverModuleHashes=loaded_module_hashes()))
            atomic_pickle(directory / "result.pkl", result)
        finally:
            if watchdog:
                faulthandler.cancel_dump_traceback_later()
            faulthandler.disable()



def _run_as_script():
    _main()


if __name__ == "__main__":
    _run_as_script()
