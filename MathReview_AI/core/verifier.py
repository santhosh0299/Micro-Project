import ast
import operator
import re
from fractions import Fraction

_ALLOWED = {
    ast.Add: operator.add, ast.Sub: operator.sub,
    ast.Mult: operator.mul, ast.Div: operator.truediv,
    ast.Pow: operator.pow, ast.Mod: operator.mod,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def normalize_math_expression(expression: str) -> str:
    """Normalize common Unicode operators, currency symbols, and thousands separators."""
    cleaned = expression.strip()
    for src, dst in (("×", "*"), ("·", "*"), ("÷", "/"), ("−", "-"), ("–", "-"), ("—", "-"), ("^", "**")):
        cleaned = cleaned.replace(src, dst)
    cleaned = re.sub(r"[₹$€£]", "", cleaned)
    cleaned = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", cleaned)
    return cleaned


def safe_numeric_eval(expression: str):
    """Evaluate basic arithmetic without eval() or arbitrary Python execution."""
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("Enter an arithmetic expression.")
    normalized = normalize_math_expression(expression)
    if len(normalized) > 250:
        raise ValueError("Expression is too long.")
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError:
        raise ValueError(
            "Invalid mathematical expression. Enter numbers and operators (+, -, *, /, ^, parentheses), or use Natural Language mode for word problems."
        )

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _ALLOWED:
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Pow) and abs(float(right)) > 10:
                raise ValueError("Exponent magnitude is limited to 10.")
            result = _ALLOWED[type(node.op)](left, right)
            if isinstance(result, complex):
                raise ValueError("Complex results are not supported.")
            if abs(float(result)) > 1e100:
                raise ValueError("Result is outside the supported range.")
            return result
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](visit(node.operand))
        raise ValueError("Only numbers, parentheses, +, -, *, /, %, and powers are supported.")

    return visit(tree)


def safe_exact_fraction(expression: str):
    """Return an exact Fraction if the expression uses integer arithmetic with division, else None."""
    normalized = normalize_math_expression(expression)
    if "/" not in normalized or "." in normalized or "**" in normalized:
        return None
    try:
        tree = ast.parse(normalized, mode="eval")
    except SyntaxError:
        raise ValueError(
            "Invalid mathematical expression. Enter numbers and operators (+, -, *, /, ^, parentheses), or use Natural Language mode for word problems."
        )

    def visit(node):
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int):
            return Fraction(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in (ast.Add, ast.Sub, ast.Mult, ast.Div):
            left, right = visit(node.left), visit(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                return left / right
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](visit(node.operand))
        raise ValueError("Not exact integer rational arithmetic")

    try:
        res = visit(tree)
        return res if res.denominator != 1 else None
    except Exception:
        return None


def _to_float(val):
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().rstrip("%")
    if "/" in s:
        return float(Fraction(s))
    return float(s)


def numeric_equal(a, b, tolerance=1e-9):
    try:
        fa, fb = _to_float(a), _to_float(b)
        return abs(fa - fb) <= tolerance * max(1.0, abs(fa), abs(fb))
    except Exception:
        return str(a).strip() == str(b).strip()

def _format_clean(val):
    if val is None:
        return ""
    if isinstance(val, float):
        rounded = round(val, 8)
        return str(int(rounded)) if rounded.is_integer() else str(rounded)
    return str(val)


def _classify_math_error(expr):
    s = str(expr)
    if "%" in s:
        return "Percentage calculations", "Check that percentages are multiplied and divided by 100 correctly."
    if "/" in s:
        return "Division and fractions", "Double-check the division or fraction simplification step by step."
    if "*" in s:
        return "Multiplication", "Verify each multiplication product carefully."
    if "-" in s:
        return "Subtraction and signs", "Check borrowing/regrouping and signs carefully when subtracting."
    if "+" in s:
        return "Addition", "Check place-value alignment and carrying when adding."
    return "General arithmetic", "Recompute the expression one operation at a time."


def verify_steps(steps):
    results = []
    prior_errors = []  # list of (step_id, claimed_num, actual_num)
    for i, step in enumerate(steps, start=1):
        sid = step.get("step_id", i)
        expr = step.get("expression", "")
        claimed = step.get("claimed_result")
        title = step.get("title", f"Step {sid}")
        try:
            norm_expr = normalize_math_expression(expr)
            actual = safe_numeric_eval(norm_expr)
            ok = claimed is None or numeric_equal(actual, claimed)

            depends_on_earlier = False
            earlier_step = None
            earlier_actual = None
            earlier_claimed = None
            for err_id, err_claimed, err_actual in prior_errors:
                if err_claimed is None:
                    continue
                tok = _format_clean(err_claimed)
                if tok and re.search(rf"(?<![\d.]){re.escape(tok)}(?![\d.])", norm_expr):
                    depends_on_earlier = True
                    earlier_step = err_id
                    earlier_actual = err_actual
                    earlier_claimed = err_claimed
                    break

            actual_str = _format_clean(actual)
            claimed_str = _format_clean(claimed)
            diff = None
            category, tip = _classify_math_error(norm_expr)

            if ok and depends_on_earlier:
                reason = (
                    f"This step's arithmetic is right ({expr} = {actual_str}), "
                    f"but it uses { _format_clean(earlier_claimed) } from Step {earlier_step} "
                    f"(which should be { _format_clean(earlier_actual) })."
                )
            elif ok:
                reason = f"Calculation is correct: {expr} = {actual_str}."
            else:
                try:
                    diff = float(claimed) - float(actual)
                    direction = "more" if diff > 0 else "less"
                    diff_str = _format_clean(abs(diff))
                    reason = (
                        f"Incorrect result: {expr} evaluates to {actual_str}, not {claimed_str} "
                        f"(off by {diff_str} {direction})."
                    )
                except Exception:
                    reason = f"Expected {actual_str}, but the submitted result was {claimed_str}."
                prior_errors.append((sid, claimed, actual))

            results.append({
                "step_id": sid,
                "title": title,
                "expression": expr,
                "claimed_result": claimed,
                "actual_result": actual,
                "actual_display": actual_str,
                "claimed_display": claimed_str,
                "status": "correct" if ok else "error",
                "reason": reason,
                "difference": diff,
                "error_category": None if ok else category,
                "tip": None if ok else tip,
                "depends_on_earlier_error": depends_on_earlier,
                "earlier_error_step": earlier_step,
            })
        except Exception as exc:
            results.append({
                "step_id": sid,
                "title": title,
                "expression": expr,
                "claimed_result": claimed,
                "actual_result": None,
                "actual_display": None,
                "claimed_display": _format_clean(claimed),
                "status": "unverifiable",
                "reason": str(exc),
                "difference": None,
                "error_category": "Unverifiable expression",
                "tip": "Write the step using numbers and standard arithmetic operators, e.g. 200 - 35 = 165.",
                "depends_on_earlier_error": False,
                "earlier_error_step": None,
            })
    return results
