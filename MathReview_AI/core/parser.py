import math
import os
import re
from fractions import Fraction
import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

from core.llm import ask_json
from core.verifier import (
    normalize_math_expression,
    safe_exact_fraction,
    safe_numeric_eval,
)

_SYMPY_TRANSFORMS = standard_transformations + (
    implicit_multiplication_application,
    convert_xor,
)


def _format_num(value):
    if isinstance(value, float):
        rounded = round(value, 8)
        if rounded.is_integer():
            return str(int(rounded))
        return str(rounded)
    return str(value)


def _format_sym(value):
    if getattr(value, "is_Integer", False):
        return str(int(value))
    if getattr(value, "is_Rational", False) and value.q != 1:
        return str(value)
    try:
        return _format_num(float(value))
    except Exception:
        return str(value)


def _clean_problem_text(problem):
    text = normalize_math_expression(problem.lower())
    text = text.replace("²", "**2").replace("³", "**3")
    return re.sub(r"(?:\s*[.?]+|(?<!\d)!+)$", "", text).strip()


def _extract_numbers(text):
    return [float(x) for x in re.findall(r"(?<![a-zA-Z\d.])-?\d+(?:\.\d+)?", text)]


def _is_safe_single_var_expr(expr_str):
    if not expr_str or not re.fullmatch(r"[0-9a-zA-Z.+\-*/^()\s]+", expr_str):
        return None
    tokens = re.findall(r"[a-zA-Z]+", expr_str)
    if not tokens or any(len(tok) != 1 for tok in tokens) or len(set(tokens)) != 1:
        return None
    return tokens[0]


def solve_expression(expression, original_question=None, topic="Arithmetic"):
    normalized = normalize_math_expression(expression)
    value = safe_numeric_eval(normalized)
    frac = safe_exact_fraction(normalized)
    if frac is not None:
        result_str = str(frac)
        final_answer = f"{frac} (≈ {_format_num(value)})"
        detected_topic = "Fractions" if topic == "Arithmetic" else topic
    else:
        result_str = _format_num(value)
        final_answer = result_str
        if topic != "Arithmetic":
            detected_topic = topic
        elif "**" in normalized:
            detected_topic = "Exponents"
        elif "." in normalized:
            detected_topic = "Decimals"
        else:
            detected_topic = "Arithmetic"

    return {
        "question": original_question or expression,
        "given": [],
        "topic": detected_topic,
        "steps": [
            {
                "title": "Evaluate the expression",
                "formula": expression.strip(),
                "calculation": f"{expression.strip()} = {result_str}",
                "expression": normalized,
                "result": result_str,
                "verified": True,
            }
        ],
        "final_answer": final_answer,
        "verification_label": "Arithmetic independently checked by Python",
    }


def _try_profit_loss(text, problem):
    if not (
        "profit" in text
        or "loss" in text
        or "shopkeeper" in text
        or "cost price" in text
        or "selling price" in text
        or ("buys" in text and "sells" in text)
        or ("bought" in text and "sold" in text)
    ):
        return None
    cp_match = re.search(
        r"(?:cost\s+price(?:\s+is)?|cp\s*(?:is|=)?|buys?\b[^0-9-]*for|bought\b[^0-9-]*for)\s*(-?\d+(?:\.\d+)?)",
        text,
    )
    sp_match = re.search(
        r"(?:selling\s+price(?:\s+is)?|sp\s*(?:is|=)?|sells?\b[^0-9-]*for|sold\b[^0-9-]*for)\s*(-?\d+(?:\.\d+)?)",
        text,
    )
    nums = _extract_numbers(text)
    if cp_match and sp_match:
        cp, sp = float(cp_match.group(1)), float(sp_match.group(1))
    elif len(nums) >= 2:
        cp, sp = nums[0], nums[1]
    else:
        return None

    is_profit = sp >= cp
    label = "Profit" if is_profit else "Loss"
    diff = sp - cp if is_profit else cp - sp
    diff_expr = f"{sp:g}-{cp:g}" if is_profit else f"{cp:g}-{sp:g}"
    diff_calc = f"{sp:g} − {cp:g} = {diff:g}" if is_profit else f"{cp:g} − {sp:g} = {diff:g}"
    pct = (diff / cp * 100) if cp else None

    steps = [
        {
            "title": "Identify the given values",
            "formula": "Cost Price (CP), Selling Price (SP)",
            "calculation": f"CP = {cp:g}; SP = {sp:g}",
            "expression": None,
            "result": None,
            "verified": False,
        },
        {
            "title": f"Calculate {label.lower()}",
            "formula": "Profit = SP − CP" if is_profit else "Loss = CP − SP",
            "calculation": diff_calc,
            "expression": diff_expr,
            "result": _format_num(diff),
            "verified": True,
        },
    ]
    if pct is not None:
        steps.append(
            {
                "title": f"Calculate {label.lower()} percentage",
                "formula": f"{label} % = ({label} ÷ CP) × 100",
                "calculation": f"({diff:g} ÷ {cp:g}) × 100 = {_format_num(pct)}%",
                "expression": f"({diff:g}/{cp:g})*100",
                "result": _format_num(pct) + "%",
                "verified": True,
            }
        )
    ans = (
        f"{label} = {_format_num(diff)}; {label} percentage = {_format_num(pct)}%"
        if pct is not None
        else f"{label} = {_format_num(diff)}"
    )
    return {
        "question": problem,
        "given": [f"Cost Price = {cp:g}", f"Selling Price = {sp:g}"],
        "topic": "Profit and Loss",
        "steps": steps,
        "final_answer": ans,
        "verification_label": "Each numerical calculation was independently checked by Python",
    }


def _try_discount(text, problem):
    if "discount" not in text:
        return None
    pct_m = re.search(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)", text)
    nums = _extract_numbers(text)
    if not pct_m or len(nums) < 2:
        return None
    rate = float(pct_m.group(1))
    others = [n for n in nums if n != rate]
    price = others[0] if others else nums[0]
    disc = rate * price / 100
    sp = price - disc
    return {
        "question": problem,
        "given": [f"Marked Price = {price:g}", f"Discount = {rate:g}%"],
        "topic": "Percentages",
        "steps": [
            {
                "title": "Calculate discount amount",
                "formula": "Discount = (Rate × Marked Price) ÷ 100",
                "calculation": f"({rate:g} × {price:g}) ÷ 100 = {_format_num(disc)}",
                "expression": f"({rate:g}*{price:g})/100",
                "result": _format_num(disc),
                "verified": True,
            },
            {
                "title": "Calculate selling price after discount",
                "formula": "Selling Price = Marked Price − Discount",
                "calculation": f"{price:g} − {_format_num(disc)} = {_format_num(sp)}",
                "expression": f"{price:g}-{disc:g}",
                "result": _format_num(sp),
                "verified": True,
            },
        ],
        "final_answer": f"Discount = {_format_num(disc)}; Final price = {_format_num(sp)}",
        "verification_label": "Each numerical calculation was independently checked by Python",
    }


def _try_compound_interest(text, problem):
    if "compound interest" not in text:
        return None
    nums = _extract_numbers(text)
    if len(nums) < 3:
        return None
    p, r, t = nums[:3]
    if t < 0 or t > 10:
        return None
    amount = p * ((1 + r / 100) ** t)
    ci = amount - p
    amount_expr = f"{p:g}*(1+{r:g}/100)**{t:g}"
    ci_expr = f"({amount_expr})-{p:g}"
    return {
        "question": problem,
        "given": [f"Principal = {p:g}", f"Rate = {r:g}%", f"Time = {t:g} years"],
        "topic": "Compound Interest",
        "steps": [
            {
                "title": "Calculate total amount",
                "formula": "A = P × (1 + R ÷ 100)^T",
                "calculation": f"{p:g} × (1 + {r:g} ÷ 100)^{t:g} = {_format_num(amount)}",
                "expression": amount_expr,
                "result": _format_num(amount),
                "verified": True,
            },
            {
                "title": "Calculate compound interest",
                "formula": "CI = A − P",
                "calculation": f"{_format_num(amount)} − {p:g} = {_format_num(ci)}",
                "expression": ci_expr,
                "result": _format_num(ci),
                "verified": True,
            },
        ],
        "final_answer": f"Compound Interest = {_format_num(ci)}; Total Amount = {_format_num(amount)}",
        "verification_label": "Each numerical calculation was independently checked by Python",
    }


def _try_simple_interest(text, problem):
    nums = _extract_numbers(text)
    if not (("simple interest" in text or ("interest" in text and "compound" not in text)) and len(nums) >= 3):
        return None
    p, r, t = nums[:3]
    months_match = re.search(r"(-?\d+(?:\.\d+)?)\s*months?", text)
    if months_match and float(months_match.group(1)) == t:
        t_years = t / 12
        t_expr = f"({t:g}/12)"
        time_label = f"{t:g} months ({_format_num(t_years)} years)"
    else:
        t_years = t
        t_expr = f"{t:g}"
        time_label = f"{t:g}"
    si = p * r * t_years / 100
    return {
        "question": problem,
        "given": [f"Principal = {p:g}", f"Rate = {r:g}%", f"Time = {time_label}"],
        "topic": "Simple Interest",
        "steps": [
            {
                "title": "Apply the simple interest formula",
                "formula": "SI = (P × R × T) ÷ 100",
                "calculation": f"({p:g} × {r:g} × {t_expr}) ÷ 100 = {_format_num(si)}",
                "expression": f"({p:g}*{r:g}*{t_expr})/100",
                "result": _format_num(si),
                "verified": True,
            }
        ],
        "final_answer": _format_num(si),
        "verification_label": "Arithmetic independently checked by Python",
    }


def _try_percentage(text, problem):
    if "simple interest" in text or "compound interest" in text or ("interest" in text and len(_extract_numbers(text)) >= 3):
        return None

    conv_frac = re.search(r"(?:convert\s+)?(-?\d+(?:\.\d+)?)\s*(?:%|percent)\s+(?:to|into|as)\s+(?:a\s+)?(fraction|decimal)", text)
    if conv_frac:
        pct = float(conv_frac.group(1))
        if conv_frac.group(2) == "decimal":
            return solve_expression(f"{pct:g}/100", original_question=problem, topic="Percentages")
        frac = Fraction(str(pct)) / 100
        return {
            "question": problem,
            "given": [f"Percentage = {pct:g}%"],
            "topic": "Percentages",
            "steps": [
                {
                    "title": "Divide by 100 and simplify",
                    "formula": "Fraction = Percentage ÷ 100",
                    "calculation": f"{pct:g} ÷ 100 = {frac}",
                    "expression": f"{pct:g}/100",
                    "result": str(frac),
                    "verified": True,
                }
            ],
            "final_answer": str(frac),
            "verification_label": "Arithmetic independently checked by Python",
        }

    to_pct = re.search(r"(?:convert\s+)?(\d+(?:\.\d+)?(?:/\d+)?)\s+(?:to|into|as)\s+(?:a\s+)?(?:%|percent|percentage)", text)
    if to_pct:
        raw = to_pct.group(1)
        expr = f"({raw})*100"
        val = safe_numeric_eval(expr)
        return {
            "question": problem,
            "given": [f"Value = {raw}"],
            "topic": "Percentages",
            "steps": [
                {
                    "title": "Multiply by 100",
                    "formula": "Percentage = Value × 100",
                    "calculation": f"({raw}) × 100 = {_format_num(val)}%",
                    "expression": expr,
                    "result": _format_num(val) + "%",
                    "verified": True,
                }
            ],
            "final_answer": f"{_format_num(val)}%",
            "verification_label": "Arithmetic independently checked by Python",
        }

    inc_dec = re.search(
        r"(increase|decrease)\s+(-?\d+(?:\.\d+)?)\s+by\s+(-?\d+(?:\.\d+)?)\s*(?:%|percent)",
        text,
    )
    if inc_dec:
        action, base, pct = inc_dec.group(1), float(inc_dec.group(2)), float(inc_dec.group(3))
        change = pct * base / 100
        op_sym, op_word = ("+", "Add") if action == "increase" else ("-", "Subtract")
        new_val = base + change if action == "increase" else base - change
        return {
            "question": problem,
            "given": [f"Original value = {base:g}", f"Percentage {action} = {pct:g}%"],
            "topic": "Percentages",
            "steps": [
                {
                    "title": "Calculate the percentage amount",
                    "formula": "Change = (Rate × Original) ÷ 100",
                    "calculation": f"({pct:g} × {base:g}) ÷ 100 = {_format_num(change)}",
                    "expression": f"({pct:g}*{base:g})/100",
                    "result": _format_num(change),
                    "verified": True,
                },
                {
                    "title": f"{op_word} the change",
                    "formula": f"New value = Original {op_sym} Change",
                    "calculation": f"{base:g} {op_sym} {_format_num(change)} = {_format_num(new_val)}",
                    "expression": f"{base:g}{op_sym}{change:g}",
                    "result": _format_num(new_val),
                    "verified": True,
                },
            ],
            "final_answer": _format_num(new_val),
            "verification_label": "Each numerical calculation was independently checked by Python",
        }

    what_pct = re.search(
        r"(-?\d+(?:\.\d+)?)\s+is\s+what\s+(?:%|percent)\s+of\s+(-?\d+(?:\.\d+)?)",
        text,
    ) or re.search(
        r"what\s+(?:%|percent)\s+of\s+(-?\d+(?:\.\d+)?)\s+is\s+(-?\d+(?:\.\d+)?)",
        text,
    )
    if what_pct:
        if "what" in what_pct.group(0).split()[0]:
            whole, part = float(what_pct.group(1)), float(what_pct.group(2))
        else:
            part, whole = float(what_pct.group(1)), float(what_pct.group(2))
        if whole == 0:
            return None
        pct_val = (part / whole) * 100
        return {
            "question": problem,
            "given": [f"Part = {part:g}", f"Whole = {whole:g}"],
            "topic": "Percentages",
            "steps": [
                {
                    "title": "Calculate percentage",
                    "formula": "Percentage = (Part ÷ Whole) × 100",
                    "calculation": f"({part:g} ÷ {whole:g}) × 100 = {_format_num(pct_val)}%",
                    "expression": f"({part:g}/{whole:g})*100",
                    "result": _format_num(pct_val) + "%",
                    "verified": True,
                }
            ],
            "final_answer": f"{_format_num(pct_val)}%",
            "verification_label": "Arithmetic independently checked by Python",
        }

    pct_of = re.search(
        r"(-?\d+(?:\.\d+)?)\s*(?:%|percent)\s+of\s+(-?\d+(?:\.\d+)?)",
        text,
    )
    nums = _extract_numbers(text)
    if pct_of:
        pct, base = float(pct_of.group(1)), float(pct_of.group(2))
    elif ("percent" in text or "%" in text) and len(nums) >= 2:
        pct, base = nums[0], nums[1]
    else:
        return None

    value = pct * base / 100
    expr = f"({pct:g}*{base:g})/100"
    return {
        "question": problem,
        "given": [f"Percentage = {pct:g}%", f"Number = {base:g}"],
        "topic": "Percentages",
        "steps": [
            {
                "title": "Use the percentage formula",
                "formula": "Percentage value = (Rate × Number) ÷ 100",
                "calculation": f"({pct:g} × {base:g}) ÷ 100 = {_format_num(value)}",
                "expression": expr,
                "result": _format_num(value),
                "verified": True,
            }
        ],
        "final_answer": _format_num(value),
        "verification_label": "Arithmetic independently checked by Python",
    }


def _try_roots_and_exponents(text, problem):
    sqrt_m = re.search(
        r"(?:square\s+root\s+of\s+|sqrt\s*\(\s*|√\s*)(-?\d+(?:\.\d+)?)\s*\)?",
        text,
    )
    if sqrt_m:
        n = float(sqrt_m.group(1))
        if n < 0:
            raise ValueError("Square root of a negative number is not a real number.")
        root = math.sqrt(n)
        return {
            "question": problem,
            "given": [f"Number = {n:g}"],
            "topic": "Roots and Exponents",
            "steps": [
                {
                    "title": "Compute the square root",
                    "formula": "√n = n^(0.5)",
                    "calculation": f"√({n:g}) = {_format_num(root)}",
                    "expression": f"({n:g})**0.5",
                    "result": _format_num(root),
                    "verified": True,
                }
            ],
            "final_answer": _format_num(root),
            "verification_label": "Arithmetic independently checked by Python",
        }

    cbrt_m = re.search(r"(?:cube\s+root\s+of|cbrt\s*\()\s*(-?\d+(?:\.\d+)?)\s*\)?", text)
    if cbrt_m:
        n = float(cbrt_m.group(1))
        sign = -1 if n < 0 else 1
        root = sign * (abs(n) ** (1 / 3))
        expr = f"-({abs(n):g})**(1/3)" if n < 0 else f"({n:g})**(1/3)"
        return {
            "question": problem,
            "given": [f"Number = {n:g}"],
            "topic": "Roots and Exponents",
            "steps": [
                {
                    "title": "Compute the cube root",
                    "formula": "∛n = n^(1/3)",
                    "calculation": f"∛({n:g}) = {_format_num(root)}",
                    "expression": expr,
                    "result": _format_num(root),
                    "verified": True,
                }
            ],
            "final_answer": _format_num(root),
            "verification_label": "Arithmetic independently checked by Python",
        }

    fact_m = re.search(r"(?:factorial\s+of\s+(\d+)|(\d+)\s*!)", text)
    if fact_m:
        n = int(fact_m.group(1) or fact_m.group(2))
        if n > 20:
            raise ValueError("Factorial input is limited to 20.")
        val = math.factorial(n)
        expr = "*".join(str(i) for i in range(1, n + 1)) if n > 0 else "1"
        return {
            "question": problem,
            "given": [f"n = {n}"],
            "topic": "Arithmetic",
            "steps": [
                {
                    "title": "Multiply consecutive positive integers",
                    "formula": "n! = 1 × 2 × ... × n",
                    "calculation": f"{n}! = {val}",
                    "expression": expr,
                    "result": str(val),
                    "verified": True,
                }
            ],
            "final_answer": str(val),
            "verification_label": "Arithmetic independently checked by Python",
        }

    pow_match = re.search(
        r"(-?\d+(?:\.\d+)?)\s*(?:raised\s+to(?:\s+the)?\s*power(?:\s+of)?|to\s+the\s+power(?:\s+of)?)\s*(-?\d+(?:\.\d+)?)",
        text,
    )
    if pow_match:
        base, exp = pow_match.group(1), pow_match.group(2)
        return solve_expression(f"{base}**{exp}", original_question=problem, topic="Exponents")
    sq_match = re.search(r"(-?\d+(?:\.\d+)?)\s*squared\b", text)
    if sq_match:
        return solve_expression(f"{sq_match.group(1)}**2", original_question=problem, topic="Exponents")
    cb_match = re.search(r"(-?\d+(?:\.\d+)?)\s*cubed\b", text)
    if cb_match:
        return solve_expression(f"{cb_match.group(1)}**3", original_question=problem, topic="Exponents")
    return None


def _try_fraction_of_number(text, problem):
    frac_of = re.search(r"(-?\d+\s*/\s*\d+)\s+of\s+(-?\d+(?:\.\d+)?)", text)
    if frac_of:
        frac_str = frac_of.group(1).replace(" ", "")
        base = frac_of.group(2)
        return solve_expression(f"({frac_str})*{base}", original_question=problem, topic="Fractions")
    word_fracs = (
        (r"half\s+of\s+(-?\d+(?:\.\d+)?)", "1/2"),
        (r"(?:one\s+)?third\s+of\s+(-?\d+(?:\.\d+)?)", "1/3"),
        (r"(?:one\s+)?(?:quarter|fourth)\s+of\s+(-?\d+(?:\.\d+)?)", "1/4"),
    )
    for pat, frac_str in word_fracs:
        m = re.search(pat, text)
        if m:
            return solve_expression(f"({frac_str})*{m.group(1)}", original_question=problem, topic="Fractions")
    return None


def _try_lcm_hcf(text, problem):
    lcm_m = re.search(r"(?:lcm|least\s+common\s+multiple)\s+(?:of\s+)?(.+)", text)
    if lcm_m:
        nums = [int(x) for x in _extract_numbers(lcm_m.group(1)) if float(x).is_integer() and x > 0]
        if len(nums) >= 2:
            ans = math.lcm(*nums)
            steps = [
                {
                    "title": "Verify divisibility by each number",
                    "formula": "LCM is divisible by every given integer",
                    "calculation": f"{ans} ÷ {n} = {ans // n}" ,
                    "expression": f"{ans}/{n}",
                    "result": str(ans // n),
                    "verified": True,
                }
                for n in nums
            ]
            return {
                "question": problem,
                "given": [f"Numbers = {', '.join(str(n) for n in nums)}"],
                "topic": "Number Theory",
                "steps": steps,
                "final_answer": str(ans),
                "verification_label": "Each divisibility check was independently verified by Python",
            }

    hcf_m = re.search(r"(?:hcf|gcd|gcf|highest\s+common\s+factor|greatest\s+common\s+divisor)\s+(?:of\s+)?(.+)", text)
    if hcf_m:
        nums = [int(x) for x in _extract_numbers(hcf_m.group(1)) if float(x).is_integer() and x > 0]
        if len(nums) >= 2:
            ans = math.gcd(*nums)
            steps = [
                {
                    "title": "Verify each number is divisible by the HCF/GCD",
                    "formula": "Number ÷ HCF gives an exact quotient",
                    "calculation": f"{n} ÷ {ans} = {n // ans}",
                    "expression": f"{n}/{ans}",
                    "result": str(n // ans),
                    "verified": True,
                }
                for n in nums
            ]
            return {
                "question": problem,
                "given": [f"Numbers = {', '.join(str(n) for n in nums)}"],
                "topic": "Number Theory",
                "steps": steps,
                "final_answer": str(ans),
                "verification_label": "Each divisibility check was independently verified by Python",
            }
    return None


def _try_geometry(text, problem):
    if "circle" in text:
        r_m = re.search(r"radius\s*(?:is|=|of)?\s*(-?\d+(?:\.\d+)?)", text)
        d_m = re.search(r"diameter\s*(?:is|=|of)?\s*(-?\d+(?:\.\d+)?)", text)
        nums = _extract_numbers(text)
        r = float(r_m.group(1)) if r_m else (float(d_m.group(1)) / 2 if d_m else (nums[0] if nums else None))
        if r is not None and r > 0:
            pi_approx = 3.14159265
            area = pi_approx * (r ** 2)
            circ = 2 * pi_approx * r
            want_circ = "circumference" in text or "perimeter" in text
            want_area = "area" in text or not want_circ
            steps, parts = [], []
            if want_area:
                steps.append(
                    {
                        "title": "Calculate area of circle",
                        "formula": "Area = π × r²",
                        "calculation": f"3.14159265 × {r:g}² = {_format_num(area)}",
                        "expression": f"3.14159265*({r:g})**2",
                        "result": _format_num(area),
                        "verified": True,
                    }
                )
                parts.append(f"Area ≈ {_format_num(area)}")
            if want_circ:
                steps.append(
                    {
                        "title": "Calculate circumference of circle",
                        "formula": "Circumference = 2 × π × r",
                        "calculation": f"2 × 3.14159265 × {r:g} = {_format_num(circ)}",
                        "expression": f"2*3.14159265*({r:g})",
                        "result": _format_num(circ),
                        "verified": True,
                    }
                )
                parts.append(f"Circumference ≈ {_format_num(circ)}")
            return {
                "question": problem,
                "given": [f"Radius = {r:g}"],
                "topic": "Geometry",
                "steps": steps,
                "final_answer": "; ".join(parts),
                "verification_label": "Each numerical calculation was independently checked by Python",
            }

    if "rectangle" in text:
        nums = _extract_numbers(text)
        if len(nums) >= 2:
            l, w = nums[0], nums[1]
            area = l * w
            perim = 2 * (l + w)
            want_perim = "perimeter" in text
            want_area = "area" in text or not want_perim
            steps, parts = [], []
            if want_area:
                steps.append(
                    {
                        "title": "Calculate area of rectangle",
                        "formula": "Area = Length × Width",
                        "calculation": f"{l:g} × {w:g} = {_format_num(area)}",
                        "expression": f"{l:g}*{w:g}",
                        "result": _format_num(area),
                        "verified": True,
                    }
                )
                parts.append(f"Area = {_format_num(area)}")
            if want_perim:
                steps.append(
                    {
                        "title": "Calculate perimeter of rectangle",
                        "formula": "Perimeter = 2 × (Length + Width)",
                        "calculation": f"2 × ({l:g} + {w:g}) = {_format_num(perim)}",
                        "expression": f"2*({l:g}+{w:g})",
                        "result": _format_num(perim),
                        "verified": True,
                    }
                )
                parts.append(f"Perimeter = {_format_num(perim)}")
            return {
                "question": problem,
                "given": [f"Length = {l:g}", f"Width = {w:g}"],
                "topic": "Geometry",
                "steps": steps,
                "final_answer": "; ".join(parts),
                "verification_label": "Each numerical calculation was independently checked by Python",
            }

    if "square" in text and "squared" not in text and "square root" not in text:
        nums = _extract_numbers(text)
        if nums:
            s = nums[0]
            area, perim = s ** 2, 4 * s
            want_perim = "perimeter" in text
            want_area = "area" in text or not want_perim
            steps, parts = [], []
            if want_area:
                steps.append(
                    {
                        "title": "Calculate area of square",
                        "formula": "Area = side²",
                        "calculation": f"{s:g}² = {_format_num(area)}",
                        "expression": f"({s:g})**2",
                        "result": _format_num(area),
                        "verified": True,
                    }
                )
                parts.append(f"Area = {_format_num(area)}")
            if want_perim:
                steps.append(
                    {
                        "title": "Calculate perimeter of square",
                        "formula": "Perimeter = 4 × side",
                        "calculation": f"4 × {s:g} = {_format_num(perim)}",
                        "expression": f"4*({s:g})",
                        "result": _format_num(perim),
                        "verified": True,
                    }
                )
                parts.append(f"Perimeter = {_format_num(perim)}")
            return {
                "question": problem,
                "given": [f"Side = {s:g}"],
                "topic": "Geometry",
                "steps": steps,
                "final_answer": "; ".join(parts),
                "verification_label": "Each numerical calculation was independently checked by Python",
            }

    if "triangle" in text and "area" in text:
        nums = _extract_numbers(text)
        if len(nums) >= 2:
            b, h = nums[0], nums[1]
            area = 0.5 * b * h
            return {
                "question": problem,
                "given": [f"Base = {b:g}", f"Height = {h:g}"],
                "topic": "Geometry",
                "steps": [
                    {
                        "title": "Calculate area of triangle",
                        "formula": "Area = 0.5 × Base × Height",
                        "calculation": f"0.5 × {b:g} × {h:g} = {_format_num(area)}",
                        "expression": f"0.5*{b:g}*{h:g}",
                        "result": _format_num(area),
                        "verified": True,
                    }
                ],
                "final_answer": _format_num(area),
                "verification_label": "Arithmetic independently checked by Python",
            }
    return None


def _try_unitary_and_sum_diff(text, problem):
    sd_m = re.search(
        r"sum\s+of\s+two\s+numbers\s+is\s+(-?\d+(?:\.\d+)?)\s+and\s+(?:their\s+)?difference\s+is\s+(-?\d+(?:\.\d+)?)",
        text,
    )
    if sd_m:
        s, d = float(sd_m.group(1)), float(sd_m.group(2))
        x, y = (s + d) / 2, (s - d) / 2
        return {
            "question": problem,
            "given": [f"Sum (x + y) = {s:g}", f"Difference (x − y) = {d:g}"],
            "topic": "Algebra",
            "steps": [
                {
                    "title": "Find the larger number",
                    "formula": "x = (Sum + Difference) ÷ 2",
                    "calculation": f"({s:g} + {d:g}) ÷ 2 = {_format_num(x)}",
                    "expression": f"({s:g}+{d:g})/2",
                    "result": _format_num(x),
                    "verified": True,
                },
                {
                    "title": "Find the smaller number",
                    "formula": "y = (Sum − Difference) ÷ 2",
                    "calculation": f"({s:g} − {d:g}) ÷ 2 = {_format_num(y)}",
                    "expression": f"({s:g}-{d:g})/2",
                    "result": _format_num(y),
                    "verified": True,
                },
            ],
            "final_answer": f"{_format_num(x)} and {_format_num(y)}",
            "verification_label": "Each numerical calculation was independently checked by Python",
        }

    unit_m = re.search(
        r"if\s+(\d+(?:\.\d+)?)\s+[a-z]+\s+cost\s+(-?\d+(?:\.\d+)?).*?cost\s+of\s+(\d+(?:\.\d+)?)",
        text,
    )
    if unit_m:
        qty1, cost1, qty2 = float(unit_m.group(1)), float(unit_m.group(2)), float(unit_m.group(3))
        if qty1 == 0:
            return None
        unit_cost = cost1 / qty1
        total_cost = unit_cost * qty2
        return {
            "question": problem,
            "given": [f"Quantity 1 = {qty1:g}", f"Total cost = {cost1:g}", f"Target quantity = {qty2:g}"],
            "topic": "Ratio",
            "steps": [
                {
                    "title": "Find cost of 1 item",
                    "formula": "Unit cost = Total cost ÷ Quantity",
                    "calculation": f"{cost1:g} ÷ {qty1:g} = {_format_num(unit_cost)}",
                    "expression": f"{cost1:g}/{qty1:g}",
                    "result": _format_num(unit_cost),
                    "verified": True,
                },
                {
                    "title": f"Find cost of {qty2:g} items",
                    "formula": "New total = Unit cost × Target quantity",
                    "calculation": f"({cost1:g} ÷ {qty1:g}) × {qty2:g} = {_format_num(total_cost)}",
                    "expression": f"({cost1:g}/{qty1:g})*{qty2:g}",
                    "result": _format_num(total_cost),
                    "verified": True,
                },
            ],
            "final_answer": _format_num(total_cost),
            "verification_label": "Each numerical calculation was independently checked by Python",
        }
    return None


def _try_ratio(text, problem):
    ratio_match = re.search(r"(\d+)\s*:\s*(\d+)", text)
    if not ratio_match or ("ratio" not in text and "simplify" not in text and "divide" not in text):
        return None
    a, b = int(ratio_match.group(1)), int(ratio_match.group(2))
    if a <= 0 or b <= 0:
        return None

    share_match = re.search(r"divide\s+(\d+(?:\.\d+)?)\s+in\s+(?:the\s+)?ratio", text)
    if share_match:
        total = float(share_match.group(1))
        parts = a + b
        s1 = total * a / parts
        s2 = total * b / parts
        return {
            "question": problem,
            "given": [f"Total = {total:g}", f"Ratio = {a}:{b}"],
            "topic": "Ratio",
            "steps": [
                {
                    "title": "Sum the ratio parts",
                    "formula": "Total parts = A + B",
                    "calculation": f"{a} + {b} = {parts}",
                    "expression": f"{a}+{b}",
                    "result": str(parts),
                    "verified": True,
                },
                {
                    "title": "Find first share",
                    "formula": "First share = Total × (A ÷ Total parts)",
                    "calculation": f"{total:g} × ({a} ÷ {parts}) = {_format_num(s1)}",
                    "expression": f"{total:g}*{a}/{parts}",
                    "result": _format_num(s1),
                    "verified": True,
                },
                {
                    "title": "Find second share",
                    "formula": "Second share = Total × (B ÷ Total parts)",
                    "calculation": f"{total:g} × ({b} ÷ {parts}) = {_format_num(s2)}",
                    "expression": f"{total:g}*{b}/{parts}",
                    "result": _format_num(s2),
                    "verified": True,
                },
            ],
            "final_answer": f"{_format_num(s1)} and {_format_num(s2)}",
            "verification_label": "Each numerical calculation was independently checked by Python",
        }

    div_match = re.search(r"divid(?:e|ing)\s+(?:both\s+)?by\s+(\d+)", text)
    divisor = int(div_match.group(1)) if div_match and int(div_match.group(1)) > 0 and a % int(div_match.group(1)) == 0 and b % int(div_match.group(1)) == 0 else math.gcd(a, b)
    r1, r2 = a // divisor, b // divisor
    return {
        "question": problem,
        "given": [f"Ratio = {a}:{b}", f"Common divisor = {divisor}"],
        "topic": "Ratio",
        "steps": [
            {
                "title": "Divide first term by the common divisor",
                "formula": "First term ÷ Divisor",
                "calculation": f"{a} ÷ {divisor} = {r1}",
                "expression": f"{a}/{divisor}",
                "result": str(r1),
                "verified": True,
            },
            {
                "title": "Divide second term by the common divisor",
                "formula": "Second term ÷ Divisor",
                "calculation": f"{b} ÷ {divisor} = {r2}",
                "expression": f"{b}/{divisor}",
                "result": str(r2),
                "verified": True,
            },
        ],
        "final_answer": f"{r1}:{r2}",
        "verification_label": "Each numerical calculation was independently checked by Python",
    }


def _try_statistics(text, problem):
    mean_match = re.search(r"(?:mean|average)\s+of\s+(.+)", text)
    if not mean_match:
        return None
    nums = _extract_numbers(mean_match.group(1))
    if len(nums) < 2:
        return None
    sum_expr = "+".join(f"{n:g}" for n in nums)
    sum_disp = " + ".join(f"{n:g}" for n in nums)
    total = sum(nums)
    count = len(nums)
    mean_val = total / count
    return {
        "question": problem,
        "given": [f"Values = {', '.join(f'{n:g}' for n in nums)}", f"Count = {count}"],
        "topic": "Statistics",
        "steps": [
            {
                "title": "Add all the values",
                "formula": "Sum = x₁ + x₂ + ... + xₙ",
                "calculation": f"{sum_disp} = {_format_num(total)}",
                "expression": sum_expr,
                "result": _format_num(total),
                "verified": True,
            },
            {
                "title": "Divide by the number of values",
                "formula": "Mean = Sum ÷ Count",
                "calculation": f"({_format_num(total)}) ÷ {count} = {_format_num(mean_val)}",
                "expression": f"({sum_expr})/{count}",
                "result": _format_num(mean_val),
                "verified": True,
            },
        ],
        "final_answer": _format_num(mean_val),
        "verification_label": "Each numerical calculation was independently checked by Python",
    }


def _try_speed_distance_time(text, problem):
    if not ("speed" in text or "distance" in text or "travels" in text or "travelled" in text or "traveled" in text):
        return None
    dist_m = re.search(r"(-?\d+(?:\.\d+)?)\s*(km|kilometers?|kilometres?|m|meters?|metres?|miles?)\b", text)
    time_m = re.search(r"(-?\d+(?:\.\d+)?)\s*(hours?|hrs?|h|minutes?|mins?|seconds?|secs?|s)\b", text)
    speed_m = re.search(r"(-?\d+(?:\.\d+)?)\s*(km/h|kmph|m/s|mph)\b", text)

    if dist_m and time_m and not speed_m:
        dist = float(dist_m.group(1))
        time = float(time_m.group(1))
        if time == 0:
            return None
        d_unit = "km" if dist_m.group(2).startswith("k") else ("m" if dist_m.group(2).startswith("m") and not dist_m.group(2).startswith("mi") else "miles")
        t_raw = time_m.group(2)
        t_unit = "h" if t_raw.startswith("h") else ("min" if t_raw.startswith("m") else "s")
        unit = "mph" if d_unit == "miles" and t_unit == "h" else f"{d_unit}/{t_unit}"
        speed = dist / time
        return {
            "question": problem,
            "given": [f"Distance = {dist:g} {d_unit}", f"Time = {time:g} {t_raw}"],
            "topic": "Speed, Distance and Time",
            "steps": [
                {
                    "title": "Apply the speed formula",
                    "formula": "Speed = Distance ÷ Time",
                    "calculation": f"{dist:g} ÷ {time:g} = {_format_num(speed)}",
                    "expression": f"{dist:g}/{time:g}",
                    "result": _format_num(speed),
                    "verified": True,
                }
            ],
            "final_answer": f"{_format_num(speed)} {unit}",
            "verification_label": "Arithmetic independently checked by Python",
        }
    if speed_m and time_m and "distance" in text:
        spd, time = float(speed_m.group(1)), float(time_m.group(1))
        dist = spd * time
        return {
            "question": problem,
            "given": [f"Speed = {spd:g} {speed_m.group(2)}", f"Time = {time:g} {time_m.group(2)}"],
            "topic": "Speed, Distance and Time",
            "steps": [
                {
                    "title": "Apply the distance formula",
                    "formula": "Distance = Speed × Time",
                    "calculation": f"{spd:g} × {time:g} = {_format_num(dist)}",
                    "expression": f"{spd:g}*{time:g}",
                    "result": _format_num(dist),
                    "verified": True,
                }
            ],
            "final_answer": _format_num(dist),
            "verification_label": "Arithmetic independently checked by Python",
        }
    return None


def _try_equation(text, problem):
    if text.count("=") != 1:
        return None
    eq_candidate = re.sub(
        r"^(?:solve(?:\s+(?:the\s+)?equation)?(?:\s+for\s+[a-z])?|find\s+(?:the\s+value\s+of\s+)?[a-z]\s+(?:if|in|for|from)?|what\s+is\s+[a-z]\s+if|if)\s*[:\-]?\s*",
        "",
        text,
    ).strip()
    eq_candidate = re.sub(r",?\s*(?:then\s+)?(?:find|solve(?:\s+for)?)\s+[a-z]\s*$", "", eq_candidate).strip()
    if eq_candidate.count("=") != 1:
        return None
    var_name = _is_safe_single_var_expr(eq_candidate.replace("=", " "))
    if not var_name:
        return None

    sym = sp.Symbol(var_name, real=True)
    lhs_raw, rhs_raw = [part.strip() for part in eq_candidate.split("=", 1)]
    if not lhs_raw or not rhs_raw:
        return None

    try:
        lhs = parse_expr(lhs_raw.replace("^", "**"), local_dict={var_name: sym}, transformations=_SYMPY_TRANSFORMS)
        rhs = parse_expr(rhs_raw.replace("^", "**"), local_dict={var_name: sym}, transformations=_SYMPY_TRANSFORMS)
        expr = sp.simplify(lhs - rhs)
        poly = sp.Poly(expr, sym)
    except Exception:
        return None

    deg = poly.degree()
    if deg == 0:
        msg = "Infinitely many solutions (identity)" if expr == 0 else "No solution"
        return {
            "question": problem,
            "given": [f"Equation: {lhs_raw} = {rhs_raw}"],
            "topic": "Algebra",
            "steps": [
                {
                    "title": "Simplify the equation",
                    "formula": f"{lhs_raw} = {rhs_raw}",
                    "calculation": f"{sp.simplify(lhs)} = {sp.simplify(rhs)}",
                    "expression": None,
                    "result": None,
                    "verified": False,
                }
            ],
            "final_answer": msg,
            "verification_label": "Symbolic simplification checked with SymPy",
        }

    if deg == 1:
        a, b = poly.all_coeffs()
        sol_sym = sp.simplify(-b / a)
        rhs_num = sp.simplify(-b)
        a_disp, b_disp = _format_sym(a), _format_sym(rhs_num)
        sol_disp = _format_sym(sol_sym)

        steps = [
            {
                "title": "Start with the given equation",
                "formula": "Linear equation in one variable",
                "calculation": f"{lhs_raw} = {rhs_raw}",
                "expression": None,
                "result": None,
                "verified": False,
            },
            {
                "title": f"Isolate the {var_name} term",
                "formula": f"ax = c  where  a = {a_disp}, c = {b_disp}",
                "calculation": f"{a_disp}{var_name} = {b_disp}" if a != 1 else f"{var_name} = {b_disp}",
                "expression": None,
                "result": None,
                "verified": False,
            },
        ]

        if a != 1:
            div_expr = f"({_format_sym(rhs_num)})/({_format_sym(a)})"
            steps.append(
                {
                    "title": f"Divide both sides by {a_disp}",
                    "formula": f"{var_name} = {b_disp} ÷ {a_disp}",
                    "calculation": f"{b_disp} ÷ {a_disp} = {sol_disp}",
                    "expression": div_expr,
                    "result": sol_disp,
                    "verified": True,
                }
            )

        try:
            lhs_val = safe_numeric_eval(str(lhs.subs(sym, sol_sym)))
            rhs_val = safe_numeric_eval(str(rhs.subs(sym, sol_sym)))
            if abs(lhs_val - rhs_val) <= 1e-9:
                lhs_num_expr = re.sub(rf"\b{re.escape(var_name)}\b", f"({sol_disp})", str(lhs))
                steps.append(
                    {
                        "title": "Verify by substitution",
                        "formula": f"Substitute {var_name} = {sol_disp} into the equation",
                        "calculation": f"{lhs_num_expr} = {_format_num(lhs_val)}",
                        "expression": lhs_num_expr,
                        "result": _format_num(lhs_val),
                        "verified": True,
                    }
                )
        except Exception:
            pass

        return {
            "question": problem,
            "given": [f"Equation: {lhs_raw} = {rhs_raw}"],
            "topic": "Algebra",
            "steps": steps,
            "final_answer": f"{var_name} = {sol_disp}",
            "verification_label": "Solved symbolically and verified numerically by Python",
        }

    # Quadratic or higher-degree polynomial in one variable
    roots = sp.solve(expr, sym)
    if not roots:
        return {
            "question": problem,
            "given": [f"Equation: {lhs_raw} = {rhs_raw}"],
            "topic": "Algebra",
            "steps": [
                {
                    "title": "Rearrange polynomial equation",
                    "formula": f"{sp.expand(expr)} = 0",
                    "calculation": "No real solutions",
                    "expression": None,
                    "result": None,
                    "verified": False,
                }
            ],
            "final_answer": "No real solutions",
            "verification_label": "Solved symbolically with SymPy",
        }

    steps = [
        {
            "title": "Write in standard polynomial form",
            "formula": "f(x) = 0",
            "calculation": f"{sp.expand(expr)} = 0",
            "expression": None,
            "result": None,
            "verified": False,
        }
    ]
    if deg == 2:
        a, b, c = poly.all_coeffs()
        disc = sp.simplify(b ** 2 - 4 * a * c)
        disc_expr = f"({_format_sym(b)})**2 - 4*({_format_sym(a)})*({_format_sym(c)})"
        try:
            disc_val = safe_numeric_eval(disc_expr)
            steps.append(
                {
                    "title": "Compute the discriminant",
                    "formula": "Δ = b² − 4ac",
                    "calculation": f"{disc_expr} = {_format_num(disc_val)}",
                    "expression": disc_expr,
                    "result": _format_num(disc_val),
                    "verified": True,
                }
            )
        except Exception:
            pass

    formatted_roots = []
    for r in roots:
        r_disp = _format_sym(r)
        formatted_roots.append(r_disp)
        try:
            lhs_val = safe_numeric_eval(str(lhs.subs(sym, r)))
            rhs_val = safe_numeric_eval(str(rhs.subs(sym, r)))
            if abs(lhs_val - rhs_val) <= 1e-8:
                check_expr = re.sub(rf"\b{re.escape(var_name)}\b", f"({r_disp})", str(lhs))
                steps.append(
                    {
                        "title": f"Verify root {var_name} = {r_disp}",
                        "formula": f"Substitute {var_name} = {r_disp}",
                        "calculation": f"{check_expr} = {_format_num(lhs_val)}",
                        "expression": check_expr,
                        "result": _format_num(lhs_val),
                        "verified": True,
                    }
                )
        except Exception:
            pass

    return {
        "question": problem,
        "given": [f"Equation: {lhs_raw} = {rhs_raw}"],
        "topic": "Algebra",
        "steps": steps,
        "final_answer": f"{var_name} = {', '.join(formatted_roots)}",
        "verification_label": "Solved symbolically and verified numerically by Python",
    }


def _try_symbolic_algebra(text, problem):
    ops = (
        (r"^(?:simplify)\s+(.+)$", "Simplify expression", sp.simplify),
        (r"^(?:expand)\s+(.+)$", "Expand expression", sp.expand),
        (r"^(?:factor(?:ise|ize)?)\s+(.+)$", "Factor expression", sp.factor),
        (r"^(?:differentiate|derivative\s+of)\s+(.+)$", "Differentiate with respect to variable", "diff"),
        (r"^(?:integrate|integral\s+of)\s+(.+)$", "Integrate with respect to variable", "integrate"),
    )
    for pat, title, fn in ops:
        m = re.match(pat, text)
        if not m:
            continue
        body = m.group(1).strip()
        var_name = _is_safe_single_var_expr(body)
        if not var_name:
            continue
        sym = sp.Symbol(var_name, real=True)
        try:
            expr = parse_expr(body.replace("^", "**"), local_dict={var_name: sym}, transformations=_SYMPY_TRANSFORMS)
            if fn == "diff":
                res = sp.diff(expr, sym)
            elif fn == "integrate":
                res = sp.integrate(expr, sym)
            else:
                res = fn(expr)
            res_str = f"{res} + C" if fn == "integrate" else str(res)
            return {
                "question": problem,
                "given": [f"Expression: {body}"],
                "topic": "Algebra",
                "steps": [
                    {
                        "title": title,
                        "formula": body,
                        "calculation": f"{body} = {res_str}",
                        "expression": None,
                        "result": None,
                        "verified": False,
                    }
                ],
                "final_answer": res_str,
                "verification_label": "Symbolic result computed with SymPy",
            }
        except Exception:
            return None
    return None


def _split_story_clauses(text):
    raw_parts = re.split(r"[.;!\n]+", text)
    clauses = []
    for part in raw_parts:
        part = part.strip()
        if not part:
            continue
        subparts = re.split(
            r",\s+(?=(?:and|then|so|how\s+many|how\s+much|find|what|she|he|they|it|there)\b)",
            part,
        )
        for sp_part in subparts:
            sp_part = sp_part.strip()
            if not sp_part:
                continue
            and_parts = re.split(
                r"\s+(?:and|then)\s+(?=(?:[a-z]+\s+){0,4}?(?:-?\d+(?:\.\d+)?))",
                sp_part,
            )
            for j, ap in enumerate(and_parts):
                ap = ap.strip()
                if ap:
                    clauses.append((ap, j > 0))
    return clauses


_STORY_ADD_VERBS = (
    "buys", "bought", "buy", "gets", "got", "get", "receives", "received", "receive",
    "finds", "found", "find", "adds", "added", "add", "gains", "gained", "gain",
    "earns", "earned", "earn", "wins", "won", "win", "bakes", "baked", "bake",
    "collects", "collected", "collect", "deposits", "deposited", "deposit",
    "makes", "made", "picks", "picked", "joined", "join", "arrived", "arrive",
    "entered", "enter", "came", "increased", "extra", "additional", "saved", "save",
    "produced", "planted", "plant", "assembled", "built", "grew", "adopted",
    "enrolled", "enroll", "hired", "hire", "packed", "loaded", "load", "born",
)
_STORY_SUB_VERBS = (
    "gives", "gave", "give", "eats", "ate", "eat", "sells", "sold", "sell",
    "spends", "spent", "spend", "loses", "lost", "lose", "uses", "used", "use",
    "removes", "removed", "remove", "breaks", "broke", "drops", "dropped",
    "withdraws", "withdrew", "takes", "took", "pays", "paid", "donates", "donated",
    "throws", "threw", "broken", "damaged", "spoiled", "absent", "missing",
    "gone", "fell", "fall", "died", "expired", "canceled", "cancelled",
    "discarded", "discard", "wasted", "waste", "subtracted", "subtract",
    "deducted", "deduct", "borrowed", "lent", "consumed", "consume",
    "burned", "burnt", "melted", "leaked", "flew", "quit", "resigned", "vacant",
)
_STORY_INIT_VERBS = (
    "has", "had", "have", "starts", "started", "there are", "there were",
    "contains", "contain", "holds", "hold", "carries", "carry", "seats", "seat",
    "consists", "includes", "include", "employed",
) + _STORY_ADD_VERBS
_PHRASAL_SUB = (
    "get off", "gets off", "got off", "step off", "stepped off",
    "check out", "checked out", "walk out", "walked out", "go out", "went out",
    "move out", "moved out", "take away", "took away", "give away", "gave away",
    "throw away", "threw away",
)
_PHRASAL_ADD = (
    "get on", "gets on", "got on", "check in", "checked in",
    "come in", "came in", "move in", "moved in",
)


def _classify_story_op(cl):
    if any(re.search(rf"\b{re.escape(p)}\b", cl) for p in _PHRASAL_SUB):
        return "sub"
    if any(re.search(rf"\b{re.escape(p)}\b", cl) for p in _PHRASAL_ADD):
        return "add"
    is_sub = any(re.search(rf"\b{v}\b", cl) for v in _STORY_SUB_VERBS)
    is_add = any(re.search(rf"\b{v}\b", cl) for v in _STORY_ADD_VERBS)
    if is_sub and not is_add:
        return "sub"
    if is_add and not is_sub:
        return "add"
    return None


def _extract_item_noun(clauses):
    skip = {"more", "times", "groups", "boxes", "total", "are", "were", "does", "did", "do", "is", "was", "left", "remaining"}
    for cl, _ in reversed(clauses):
        m = re.search(r"how\s+many\s+([a-z]+)", cl)
        if m and m.group(1) not in skip:
            return m.group(1)
    return None


def _try_story_word_problem(text, problem):
    clauses = _split_story_clauses(text)
    if len(clauses) < 2:
        return None
    all_nums = _extract_numbers(text)
    if len(all_nums) < 2:
        return None

    steps = []
    given = []
    running = None
    last_op = None
    idx = 0

    while idx < len(clauses):
        cl, from_conjunction = clauses[idx]
        nums = _extract_numbers(cl)

        # Question-only clause (0 numbers)
        if not nums:
            idx += 1
            continue

        # Two-clause "N groups" + "each ... contains/has M" (or "N per hour" + "M hours")
        if (
            running is None
            and len(nums) == 1
            and idx + 1 < len(clauses)
            and (
                re.search(r"\b(?:each|every|per)\b", clauses[idx + 1][0])
                or re.search(r"\b(?:each|every|per)\b", cl)
            )
        ):
            next_nums = _extract_numbers(clauses[idx + 1][0])
            if len(next_nums) == 1:
                g, per = nums[0], next_nums[0]
                running = g * per
                last_op = "add"
                given.extend([f"Number of groups = {g:g}", f"Items per group = {per:g}"])
                steps.append(
                    {
                        "title": "Multiply groups by items per group",
                        "formula": "Total = Groups × Items per group",
                        "calculation": f"{g:g} × {per:g} = {_format_num(running)}",
                        "expression": f"{g:g}*{per:g}",
                        "result": _format_num(running),
                        "verified": True,
                    }
                )
                idx += 2
                continue

        # Single-clause "N boxes with M ... each"
        if len(nums) == 2 and re.search(r"\b(?:each|every|per)\b", cl):
            a, b = nums[0], nums[1]
            prod = a * b
            if running is None:
                running = prod
                last_op = "add"
                given.extend([f"Groups = {a:g}", f"Per group = {b:g}"])
                steps.append(
                    {
                        "title": "Multiply groups by items per group",
                        "formula": "Total = Groups × Items per group",
                        "calculation": f"{a:g} × {b:g} = {_format_num(prod)}",
                        "expression": f"{a:g}*{b:g}",
                        "result": _format_num(prod),
                        "verified": True,
                    }
                )
                idx += 1
                continue
            op = _classify_story_op(cl)
            if op == "sub":
                new_val = running - prod
                last_op = "sub"
                steps.append(
                    {
                        "title": "Subtract repeated amount",
                        "formula": "Remaining = Current − (Groups × Each)",
                        "calculation": f"{_format_num(running)} − ({a:g} × {b:g}) = {_format_num(new_val)}",
                        "expression": f"{running:g}-({a:g}*{b:g})",
                        "result": _format_num(new_val),
                        "verified": True,
                    }
                )
                running = new_val
                idx += 1
                continue
            if op == "add":
                new_val = running + prod
                last_op = "add"
                steps.append(
                    {
                        "title": "Add repeated amount",
                        "formula": "Total = Current + (Groups × Each)",
                        "calculation": f"{_format_num(running)} + ({a:g} × {b:g}) = {_format_num(new_val)}",
                        "expression": f"{running:g}+({a:g}*{b:g})",
                        "result": _format_num(new_val),
                        "verified": True,
                    }
                )
                running = new_val
                idx += 1
                continue
            return None

        if len(nums) != 1:
            return None

        val = nums[0]
        if running is None:
            if any(re.search(rf"\b{v}\b", cl) for v in _STORY_INIT_VERBS):
                running = val
                last_op = "add"
                given.append(f"Starting quantity = {val:g}")
                steps.append(
                    {
                        "title": "Identify the starting quantity",
                        "formula": "Initial amount",
                        "calculation": f"Starting amount = {val:g}",
                        "expression": None,
                        "result": None,
                        "verified": False,
                    }
                )
                idx += 1
                continue
            return None

        # Division / equal sharing
        if re.search(r"\b(?:equally|divide|divided|split|share|shared)\b", cl) and re.search(r"\b(?:among|between|into|by)\b", cl):
            if val == 0:
                return None
            new_val = running / val
            last_op = None
            steps.append(
                {
                    "title": "Divide equally",
                    "formula": "Each share = Total ÷ Parts",
                    "calculation": f"{_format_num(running)} ÷ {val:g} = {_format_num(new_val)}",
                    "expression": f"{running:g}/{val:g}",
                    "result": _format_num(new_val),
                    "verified": True,
                }
            )
            running = new_val
            idx += 1
            continue

        op = _classify_story_op(cl)
        if op is None and from_conjunction and last_op in ("add", "sub"):
            op = last_op

        if op == "sub":
            new_val = running - val
            last_op = "sub"
            steps.append(
                {
                    "title": "Subtract the removed/absent amount",
                    "formula": "Remaining = Current − Amount removed",
                    "calculation": f"{_format_num(running)} − {val:g} = {_format_num(new_val)}",
                    "expression": f"{running:g}-{val:g}",
                    "result": _format_num(new_val),
                    "verified": True,
                }
            )
            running = new_val
            idx += 1
            continue
        if op == "add":
            new_val = running + val
            last_op = "add"
            steps.append(
                {
                    "title": "Add the additional amount",
                    "formula": "New total = Current + Added amount",
                    "calculation": f"{_format_num(running)} + {val:g} = {_format_num(new_val)}",
                    "expression": f"{running:g}+{val:g}",
                    "result": _format_num(new_val),
                    "verified": True,
                }
            )
            running = new_val
            idx += 1
            continue
        return None

    verified_count = sum(1 for s in steps if s.get("verified"))
    if running is None or verified_count < 1:
        return None

    noun = _extract_item_noun(clauses)
    final_ans = f"{_format_num(running)} {noun}" if noun else _format_num(running)
    return {
        "question": problem,
        "given": given,
        "topic": "Word Problems",
        "steps": steps,
        "final_answer": final_ans,
        "verification_label": "Each numerical calculation was independently checked by Python",
    }


def _try_natural_arithmetic(text, problem):
    sub_m = re.match(r"^subtract\s+(-?\d+(?:\.\d+)?)\s+from\s+(-?\d+(?:\.\d+)?)$", text)
    if sub_m:
        return solve_expression(f"{sub_m.group(2)}-{sub_m.group(1)}", original_question=problem)

    diff_m = re.match(r"^(?:find\s+the\s+)?difference\s+between\s+(-?\d+(?:\.\d+)?)\s+and\s+(-?\d+(?:\.\d+)?)$", text)
    if diff_m:
        return solve_expression(f"{diff_m.group(1)}-{diff_m.group(2)}", original_question=problem)

    add_m = re.match(r"^(?:add|sum\s+of|find\s+the\s+sum\s+of)\s+(.+)$", text)
    if add_m:
        nums = _extract_numbers(add_m.group(1))
        if len(nums) >= 2:
            return solve_expression("+".join(f"{n:g}" for n in nums), original_question=problem)

    mul_m = re.match(r"^(?:multiply|product\s+of|find\s+the\s+product\s+of)\s+(-?\d+(?:\.\d+)?)\s+(?:by|and)\s+(-?\d+(?:\.\d+)?)$", text)
    if mul_m:
        return solve_expression(f"{mul_m.group(1)}*{mul_m.group(2)}", original_question=problem)

    div_m = re.match(r"^divide\s+(-?\d+(?:\.\d+)?)\s+by\s+(-?\d+(?:\.\d+)?)$", text)
    if div_m:
        return solve_expression(f"{div_m.group(1)}/{div_m.group(2)}", original_question=problem)

    stripped = re.sub(
        r"^(?:calculate|compute|evaluate|simplify|what\s+is(?:\s+the\s+value\s+of)?|find(?:\s+the\s+value\s+of)?|solve)\s+",
        "",
        text,
    ).strip()
    stripped = re.sub(r"\s*=\s*\??$", "", stripped).strip()
    word_ops = stripped
    for w, op in (
        (r"\bmultiplied\s+by\b", "*"),
        (r"\btimes\b", "*"),
        (r"\bdivided\s+by\b", "/"),
        (r"\bplus\b", "+"),
        (r"\bminus\b", "-"),
        (r"\bmodulo\b", "%"),
        (r"\bmod\b", "%"),
    ):
        word_ops = re.sub(w, op, word_ops)

    for candidate in (stripped, word_ops):
        try:
            return solve_expression(candidate, original_question=problem)
        except Exception:
            pass
    return None


def _try_llm_fallback(problem):
    if not os.getenv("OPENAI_API_KEY"):
        return None
    system = (
        "You are a careful mathematics tutor. Solve the problem step by step and return JSON with keys: "
        '"topic" (string), "given" (list of strings), "steps" (list of objects with keys '
        '"title", "formula", "calculation", "expression", "result"), and "final_answer" (string). '
        'Put a pure Python arithmetic expression using +, -, *, /, **, % in "expression" whenever a step performs a numeric calculation, or null otherwise.'
    )
    data = ask_json(system, problem)
    if not isinstance(data, dict) or not data.get("steps"):
        return None

    cleaned_steps = []
    for step in data.get("steps", []):
        if not isinstance(step, dict):
            continue
        expr = step.get("expression")
        verified = False
        if isinstance(expr, str) and expr.strip():
            try:
                safe_numeric_eval(expr)
                verified = True
            except Exception:
                expr = None
        cleaned_steps.append(
            {
                "title": str(step.get("title", "Calculation")),
                "formula": str(step.get("formula", "")),
                "calculation": str(step.get("calculation", "")),
                "expression": expr,
                "result": str(step["result"]) if step.get("result") is not None else None,
                "verified": verified,
            }
        )
    if not cleaned_steps:
        return None
    return {
        "question": problem,
        "given": [str(g) for g in data.get("given", [])],
        "topic": str(data.get("topic", "Mathematics")),
        "steps": cleaned_steps,
        "final_answer": str(data.get("final_answer", "")),
        "verification_label": "AI-assisted interpretation; arithmetic steps checked by Python where possible",
    }


def _word_problem(problem):
    text = _clean_problem_text(problem)
    for solver in (
        _try_profit_loss,
        _try_discount,
        _try_compound_interest,
        _try_simple_interest,
        _try_percentage,
        _try_roots_and_exponents,
        _try_fraction_of_number,
        _try_lcm_hcf,
        _try_geometry,
        _try_unitary_and_sum_diff,
        _try_ratio,
        _try_statistics,
        _try_speed_distance_time,
        _try_equation,
        _try_symbolic_algebra,
        _try_story_word_problem,
    ):
        result = solver(text, problem)
        if result:
            return result
    return _try_natural_arithmetic(text, problem)


def solve_question(problem, mode="Natural Language"):
    problem = problem.strip()
    if not problem:
        raise ValueError("Enter a question or expression.")
    if mode == "Mathematical Expression":
        cleaned = re.sub(r"\s*=\s*\??$", "", problem).strip()
        try:
            return solve_expression(cleaned, original_question=problem)
        except Exception as expr_exc:
            if re.search(r"[a-zA-Z]{2,}", problem):
                result = _word_problem(problem)
                if result:
                    return result
                llm_result = _try_llm_fallback(problem)
                if llm_result:
                    return llm_result
            raise expr_exc
    result = _word_problem(problem)
    if result:
        return result
    try:
        return solve_expression(problem)
    except Exception:
        pass
    llm_result = _try_llm_fallback(problem)
    if llm_result:
        return llm_result
    raise ValueError(
        "I could not safely interpret this word problem. Try Mathematical Expression mode, rephrase the question, or configure an OpenAI API key for AI-assisted interpretation."
    )


def _is_math_token_line(line):
    return bool(
        re.fullmatch(r"(?:-?\d+(?:\.\d+)?%?|[+\-−–*×·/÷^()=])", line)
    )


def _preprocess_working_lines(solution):
    raw_lines = [ln.strip() for ln in solution.splitlines() if ln.strip()]
    collapsed = []
    i = 0
    while i < len(raw_lines):
        if _is_math_token_line(raw_lines[i]):
            j = i
            tokens = []
            while j < len(raw_lines) and _is_math_token_line(raw_lines[j]):
                tokens.append(raw_lines[j])
                j += 1
            joined = " ".join(tokens)
            if len(tokens) >= 3 and "=" in tokens and any(t in "+-−–*×·/÷^" for t in tokens):
                collapsed.append((joined, True))
                i = j
                continue
        collapsed.append((raw_lines[i], False))
        i += 1

    # Deduplicate adjacent exact equation duplicates (e.g. KaTeX block followed by inline repeat)
    deduped = []
    prev_sig = None
    for line, from_collapsed in collapsed:
        cleaned = re.sub(r"[.]+$", "", line).strip()
        sig = normalize_math_expression(cleaned).replace(" ", "")
        if prev_sig is not None and sig == prev_sig:
            prev_sig = sig
            continue
        deduped.append(cleaned)
        prev_sig = sig if from_collapsed and "=" in cleaned else None
    return deduped


def parse_solution(problem, solution):
    lines = _preprocess_working_lines(solution)
    steps = []
    all_items = []
    pending_label = None
    step_num = 0
    last_claimed_display = None

    for raw in lines:
        if raw.endswith(":") and "=" not in raw:
            pending_label = raw.rstrip(":").strip()
            continue

        # Strip optional inline label prefix like "Multiply: 8×25=200" or "Step 1: 2+2=4"
        inline_label = None
        label_m = re.match(r"^([A-Za-z][A-Za-z0-9\s-]{0,30}):\s*(.+)$", raw)
        body = raw
        if label_m and "=" in label_m.group(2):
            inline_label = label_m.group(1).strip()
            body = label_m.group(2).strip()

        title = inline_label or pending_label
        pending_label = None

        eq_match = re.match(r"(.+?)\s*=\s*(-?\d+(?:\.\d+)?(?:/\d+)?%?)\s*$", body)
        if eq_match:
            lhs = eq_match.group(1).strip()
            rhs_raw = eq_match.group(2).strip()
            claimed_str = rhs_raw.rstrip("%")
            claimed_val = (
                float(claimed_str.split("/")[0]) / float(claimed_str.split("/")[1])
                if "/" in claimed_str
                else float(claimed_str)
            )
            step_num += 1
            is_calc = False
            try:
                safe_numeric_eval(lhs)
                is_calc = True
            except Exception:
                if re.search(r"[+\-*/×÷^%]", lhs) and re.search(r"\d", lhs):
                    is_calc = True

            if is_calc:
                step_title = title or "Calculation"
                entry = {
                    "step_id": step_num,
                    "kind": "calculation",
                    "title": step_title,
                    "text": f"{lhs} = {rhs_raw}",
                    "expression": lhs,
                    "claimed_result": claimed_val,
                    "claimed_display": rhs_raw,
                }
                steps.append(entry)
                all_items.append(entry)
                last_claimed_display = rhs_raw
            else:
                all_items.append(
                    {
                        "step_id": step_num,
                        "kind": "given",
                        "title": title or lhs,
                        "text": f"{lhs} = {rhs_raw}",
                        "expression": None,
                        "claimed_result": None,
                        "claimed_display": rhs_raw,
                    }
                )
        elif "=" in body:
            step_num += 1
            all_items.append(
                {
                    "step_id": step_num,
                    "kind": "given",
                    "title": title or "Statement",
                    "text": body,
                    "expression": None,
                    "claimed_result": None,
                    "claimed_display": None,
                }
            )

    return {
        "steps": steps,
        "all_items": all_items,
        "final_answer": last_claimed_display,
        "topic": "Arithmetic",
        "parser_mode": "enhanced",
    }
