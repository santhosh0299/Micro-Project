from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.backends.backend_agg import FigureCanvasAgg

def create_solution_image(solution, output_path):
    steps = solution.get("steps", [])
    lines = ["MATHREVIEW AI", "STEP-BY-STEP SOLUTION", "",
             "Question: " + solution.get("question","")]
    if solution.get("given"):
        lines += ["", "GIVEN:"] + ["• " + x for x in solution["given"]]
    lines += ["", "WORKING:"]
    for i, step in enumerate(steps, 1):
        lines += [f"{i}. {step.get('title','Calculation')}",
                  "   " + step.get("formula",""),
                  "   " + step.get("calculation","")]
    lines += ["", "FINAL ANSWER: " + str(solution.get("final_answer","")),
              "", solution.get("verification_label",""),
              "", "AI explains, Python verifies, and students learn."]
    height = max(5.5, 0.42 * len(lines) + 1.5)
    fig = plt.figure(figsize=(10, height), facecolor="#ffffff")
    ax = fig.add_axes([0.06,0.04,0.88,0.92])
    ax.axis("off")
    y = 1.0
    for idx, line in enumerate(lines):
        if idx == 0:
            ax.text(0, y, line, fontsize=20, weight="bold", color="#183153", va="top"); y -= 0.065
        elif line in ("STEP-BY-STEP SOLUTION","GIVEN:","WORKING:") or line.startswith("FINAL ANSWER:"):
            ax.text(0, y, line, fontsize=13, weight="bold", color="#245b9e", va="top"); y -= 0.055
        else:
            ax.text(0, y, line, fontsize=10.5, color="#202938", va="top"); y -= 0.043
    fig.savefig(output_path, dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    return output_path
