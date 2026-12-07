"""Optional terminal entry point. The notebook runs the same model functions."""
from pathlib import Path
import argparse

from dsm_model import DSMModel
from dsm_plot import save_figures


def main():
    folder = Path(__file__).resolve().parent
    parser = argparse.ArgumentParser(description="Run the Craftwerk parameter DSM.")
    parser.add_argument("--mode", choices=["excel", "csv"], default="excel")
    parser.add_argument("--parameters", type=Path, default=folder / "inputs" / "craftwerk_parameters_combined_SI_henri.xlsx")
    parser.add_argument("--dependencies", type=Path, default=folder / "inputs" / "craftwerk_dependencies_combined_SI_henri.xlsx")
    parser.add_argument("--examples", action="store_true", help="Read Examples sheets explicitly, for demonstration only.")
    parser.add_argument("--goal-demo", action="store_true", help="Export the three-tab goal demo to outputs_goal/ by default.")
    parser.add_argument("--output", type=Path, help="Output folder; defaults to outputs/ or outputs_goal/ for the goal demo.")
    args = parser.parse_args()
    if args.output is None:
        args.output = folder / ("outputs_goal" if args.goal_demo else "outputs")
    if args.mode == "csv":
        model = DSMModel(folder)
    else:
        model = DSMModel.from_excel(args.parameters, args.dependencies,
                                    parameters_sheet="Examples" if args.examples else "Parameters",
                                    dependencies_sheet="Examples" if args.examples else "Dependencies")
    sequence = model.sequence
    print(f"Sequence: {len(sequence.order)} parameters; {len(sequence.blocks)} blocks; "
          f"{len(sequence.feedback_blocks)} coupled blocks.")
    for number, block in enumerate(sequence.feedback_blocks, 1):
        print(f"  Coupled block {number}: {', '.join(block)}")
    result = model.evaluate()
    result.export(args.output)
    save_figures(result, args.output, goal_demo=args.goal_demo)
    columns = ["name", "role", "value", "unit"]
    if "calculation_status" in result.parameters: columns.append("calculation_status")
    print(result.parameters[columns].to_string())
    print(f"\n{len(result.graph.nodes)} parameters; {len(result.graph.edges)} dependencies.")
    print("\nSigned direct sensitivities:")
    print(result.dependencies[["source", "target", "type", "e"]].to_string(index=False))
    if not result.issues.empty:
        print("\nPending information and validation messages:")
        print(result.issues.to_string(index=False))
    print(f"\nFigures and CSV results saved in {args.output.name}/.")


if __name__ == "__main__":
    main()
