"""Execute notebook cells in one in-process IPython kernel.

Run with: python tests/execute_notebook.py
This verifies cell code and saves actual rich outputs, including PNG and Plotly.
It does not test the Jupyter browser UI or external kernel startup.
"""
import os
import sys
import argparse
from pathlib import Path

import nbformat
from IPython.utils.capture import capture_output
from ipykernel.inprocess.manager import InProcessKernelManager
from traitlets.config import Config


def main():
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="Execute the main or goal demo notebook.")
    parser.add_argument("--notebook", choices=["DSM_mart_update.ipynb", "DSM_goal_version.ipynb"],
                        default="DSM_mart_update.ipynb")
    notebook_path = root / parser.parse_args().notebook
    notebook = nbformat.read(notebook_path, as_version=4)
    previous_cwd = Path.cwd()
    progress = sys.stdout
    manager = InProcessKernelManager(config=Config({"HistoryManager": {"hist_file": ":memory:"}}))
    manager.start_kernel()
    shell = manager.kernel.shell
    count = 0
    try:
        os.chdir(root)
        for cell in notebook.cells:
            if cell.cell_type != "code":
                continue
            count += 1
            print(f"Running code cell {count}...", file=progress, flush=True)
            with capture_output() as captured:
                executed = shell.run_cell(cell.source, store_history=True)
            if executed.error_before_exec or executed.error_in_exec:
                raise RuntimeError(f"Notebook cell {count} failed: "
                                   f"{executed.error_before_exec or executed.error_in_exec}")
            outputs = []
            if captured.stdout:
                outputs.append(nbformat.v4.new_output("stream", name="stdout", text=captured.stdout))
            if captured.stderr:
                outputs.append(nbformat.v4.new_output("stream", name="stderr", text=captured.stderr))
            for output in captured.outputs:
                outputs.append(nbformat.v4.new_output(
                    "display_data", data=output.data, metadata=output.metadata or {}
                ))
            if executed.result is not None:
                data, metadata = shell.display_formatter.format(executed.result)
                if data:
                    outputs.append(nbformat.v4.new_output(
                        "execute_result", data=data, metadata=metadata, execution_count=count
                    ))
            cell.execution_count = count
            cell.outputs = outputs
        nbformat.validate(notebook)
        nbformat.write(notebook, notebook_path)
    finally:
        manager.shutdown_kernel()
        os.chdir(previous_cwd)
    print(f"Executed {count} code cells in order; no errors. Saved {notebook_path.name}.", file=progress)


if __name__ == "__main__":
    main()
