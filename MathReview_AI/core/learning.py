from collections import Counter
from datetime import date, timedelta

def classify_error(expression, text=""):
    s = (str(expression) + " " + str(text)).lower()
    for key, label in [("%","Percentage calculations"),("/","Division and fractions"),
                       ("*","Multiplication"),("-","Subtraction and signs"),("+","Addition")]:
        if key in s:
            return label
    return "General arithmetic"

def misconception_report(history_rows):
    counts = Counter()
    for row in history_rows:
        if row.get("errors", 0):
            counts[row.get("category") or "General arithmetic"] += row.get("errors", 0)
    findings = [{"category":k,"count":v,"tip":f"Review the formula and practise 3–5 {k.lower()} questions."}
                for k,v in counts.most_common()]
    return findings, ("Focus on the topics with the most recorded errors." if findings else "No recorded errors yet. Keep practising.")

def learning_streak(history_rows):
    days = {r.get("created_at","")[:10] for r in history_rows if r.get("created_at")}
    if not days:
        return 0
    today = date.today()
    cursor = today if today.isoformat() in days else today - timedelta(days=1)
    count = 0
    while cursor.isoformat() in days:
        count += 1
        cursor -= timedelta(days=1)
    return count
