import streamlit as st
import pandas as pd
import plotly.express as px
import tempfile, os
from fractions import Fraction
from pathlib import Path

from core.database import init_db, authenticate, register_user, save_attempt, get_attempts, get_users
from core.parser import solve_question, parse_solution
from core.verifier import verify_steps, safe_numeric_eval
from core.learning import misconception_report, learning_streak
from core.question_bank import QUESTIONS
from core.ocr import read_handwritten_solution
from core.replay import build_replay
from core.solution_renderer import create_solution_image
from core.pdf_generator import create_solution_pdf

st.set_page_config(page_title="MathReview AI", page_icon="📘", layout="wide")
init_db()

st.markdown("""
<style>
.block-container{padding-top:1.5rem;max-width:1450px}
[data-testid="stSidebar"]{border-right:1px solid rgba(120,120,120,.18)}
.hero{padding:1.35rem 1.5rem;border-radius:18px;background:linear-gradient(115deg,#132b4a,#285c91);color:white;margin-bottom:1rem}
.hero h1{color:white;margin:0}.hero p{color:#e6eef8;margin:.4rem 0 0}
.metric-card{padding:1rem;border:1px solid rgba(120,120,120,.25);border-radius:14px}
.step-card{padding:1rem;border:1px solid rgba(120,120,120,.22);border-radius:12px;margin:.5rem 0}
.small-muted{color:gray;font-size:.85rem}
</style>
""", unsafe_allow_html=True)

def login_screen():
    st.markdown('<div class="hero"><h1>📘 MathReview AI</h1><p>AI explains, Python verifies, and students learn.</p></div>', unsafe_allow_html=True)
    login_tab, register_tab = st.tabs(["Login","Create student account"])
    with login_tab:
        with st.form("login_form"):
            email = st.text_input("Email")
            password = st.text_input("Password", type="password")
            submit = st.form_submit_button("Login", width="stretch")
        if submit:
            user = authenticate(email,password)
            if user:
                st.session_state.user = user
                st.rerun()
            else:
                st.error("Incorrect email or password.")
        st.info("Demo teacher: teacher@mathreview.ai  |  Password: Teacher@123")
    with register_tab:
        with st.form("register_form"):
            name = st.text_input("Full name")
            email = st.text_input("Email address", key="reg_email")
            password = st.text_input("Password (minimum 8 characters)", type="password", key="reg_pass")
            confirm = st.text_input("Confirm password", type="password")
            submit = st.form_submit_button("Create student account", width="stretch")
        if submit:
            if password != confirm:
                st.error("Passwords do not match.")
            else:
                ok,msg = register_user(name,email,password)
                (st.success if ok else st.error)(msg)

if "user" not in st.session_state:
    login_screen()
    st.stop()

user = st.session_state.user
user_id, role = user["id"], user["role"]
history = get_attempts(user_id)
all_users = get_users()

with st.sidebar:
    st.markdown("## 📘 MathReview AI")
    st.caption(f"{user['name']} · {role.title()}")
    pages = ["Dashboard","Math Solver & Reviewer","Handwritten Analyzer","Question Library","Error Investigation","My Learning Profile","Adaptive Practice","Learning History"]
    if role == "teacher":
        pages += ["Teacher Analytics","Question Management"]
    if st.session_state.get("nav_page") not in pages:
        st.session_state.nav_page = "Dashboard"
    page = st.radio("NAVIGATION",pages,key="nav_page",label_visibility="collapsed")
    st.divider()
    if st.button("Log out", width="stretch"):
        del st.session_state.user
        st.rerun()

def _parse_claimed_result(raw):
    if not raw:
        return None
    cleaned = str(raw).strip().rstrip("%")
    try:
        return float(Fraction(cleaned)) if "/" in cleaned else float(cleaned)
    except Exception:
        return None


def render_solution(sol, key_prefix="solver"):
    st.markdown("### Step-by-step solution")
    st.caption(sol.get("verification_label",""))
    if sol.get("given"):
        st.markdown("**Given information**")
        for x in sol["given"]:
            st.write("•",x)
    for i,step in enumerate(sol.get("steps",[]),1):
        with st.container(border=True):
            st.markdown(f"**Step {i}: {step.get('title','Calculation')}**")
            if step.get("formula"): st.markdown(f"Formula: `{step['formula']}`")
            if step.get("calculation"): st.latex(step["calculation"].replace("×",r"\times ").replace("÷",r"\div ").replace("%",r"\%"))
            if step.get("verified"):
                st.success("Arithmetic independently checked by Python")
            else:
                st.info("Explanation / given information; not an arithmetic verification")
    st.markdown("### Final answer")
    st.success(str(sol.get("final_answer","")))
    col1,col2 = st.columns(2)
    with col1:
        if st.button("Generate solution image",key=f"{key_prefix}_gen_img",width="stretch"):
            path = Path(tempfile.gettempdir()) / "mathreview_solution.png"
            create_solution_image(sol,path)
            st.session_state[f"{key_prefix}_image"] = str(path)
    with col2:
        if st.button("Generate solution PDF",key=f"{key_prefix}_gen_pdf",width="stretch"):
            path = Path(tempfile.gettempdir()) / "mathreview_solution.pdf"
            create_solution_pdf(sol,path)
            st.session_state[f"{key_prefix}_pdf"] = str(path)
    img_path = st.session_state.get(f"{key_prefix}_image")
    if img_path and Path(img_path).exists():
        with open(img_path,"rb") as f:
            st.download_button("⬇ Download solution image (PNG)",f,file_name="MathReview_solution.png",mime="image/png",key=f"{key_prefix}_dl_img")
        st.image(img_path,caption="Generated solution image",width="stretch")
    pdf_path = st.session_state.get(f"{key_prefix}_pdf")
    if pdf_path and Path(pdf_path).exists():
        with open(pdf_path,"rb") as f:
            st.download_button("⬇ Download solution PDF",f,file_name="MathReview_solution.pdf",mime="application/pdf",key=f"{key_prefix}_dl_pdf")


def solve_and_record(question, mode, state_prefix="solver"):
    global history
    try:
        sol = solve_question(question, mode)
    except Exception as exc:
        st.error(str(exc))
        return
    st.session_state[f"{state_prefix}_solution"] = sol
    st.session_state.last_question = question
    st.session_state.pop(f"{state_prefix}_image", None)
    st.session_state.pop(f"{state_prefix}_pdf", None)
    st.success("Solution generated.")
    render_solution(sol, key_prefix=state_prefix)
    verified_steps = [s for s in sol["steps"] if s.get("verified") and s.get("expression")]
    checks = verify_steps([{"step_id":i+1,"expression":s["expression"],"claimed_result":_parse_claimed_result(s.get("result"))} for i,s in enumerate(verified_steps)])
    save_attempt(user_id, question, sol["final_answer"], sol["topic"], len(sol["steps"]),
                 sum(c["status"]=="error" for c in checks),
                 sum(not s.get("verified") for s in sol["steps"]), sol["topic"], checks)
    history = get_attempts(user_id)


def _open_in_solver(question_text):
    st.session_state.solver_question = question_text
    st.session_state.pop("solver_solution", None)
    st.session_state.nav_page = "Math Solver & Reviewer"


def render_quick_solver(title="Quick Math Solver", state_prefix="dash"):
    st.subheader(title)
    mode = st.radio("Input type", ["Natural Language", "Mathematical Expression"], horizontal=True, key=f"{state_prefix}_mode")
    question = st.text_area(
        "Enter a mathematical question or expression",
        height=100,
        key=f"{state_prefix}_question",
        placeholder="Example: A shopkeeper buys a product for ₹800 and sells it for ₹1,000. Find profit and profit percentage.",
    )
    if st.button("Solve step by step", type="primary", key=f"{state_prefix}_solve_btn"):
        solve_and_record(question, mode, state_prefix=state_prefix)
    elif st.session_state.get(f"{state_prefix}_solution"):
        render_solution(st.session_state[f"{state_prefix}_solution"], key_prefix=state_prefix)

def dashboard():
    st.markdown(f'<div class="hero"><h1>Welcome back, {user["name"]} 👋</h1><p>Your mathematics learning overview and next steps.</p></div>',unsafe_allow_html=True)
    if role == "teacher":
        attempts = get_attempts(None,1000)
        students = [x for x in all_users if x["role"]=="student"]
        total = len(attempts)
        errs = sum(x["errors"] for x in attempts)
        verified = sum(max(0,x["total_steps"]-x["unverifiable"]) for x in attempts)
        acc = max(0, round(100*(verified-errs)/verified,1)) if verified else 0
        cols=st.columns(4)
        for c,label,val in zip(cols,["Students","Practice attempts","Recorded errors","Approx. accuracy"],[len(students),total,errs,f"{acc}%"]):
            c.metric(label,val)
        if attempts:
            df=pd.DataFrame(attempts)
            st.subheader("Class activity")
            bytopic=df.groupby("topic",dropna=False).agg(attempts=("id","count"),errors=("errors","sum")).reset_index()
            st.plotly_chart(px.bar(bytopic,x="topic",y="attempts",color="errors",title="Attempts by topic"),width="stretch")
            st.subheader("Recent student attempts")
            st.dataframe(df[["created_at","student_name","problem","topic","errors"]].head(12),width="stretch",hide_index=True)
        else: st.info("No student attempts have been recorded yet.")
        st.divider()
        render_quick_solver("Quick Math Solver", state_prefix="dash")
        return

    total=len(history); errors=sum(x["errors"] for x in history)
    step_count=sum(x["total_steps"] for x in history)
    checked=sum(max(0,x["total_steps"]-x["unverifiable"]) for x in history)
    correct=max(0,checked-errors)
    accuracy=round(100*correct/checked,1) if checked else 0
    streak=learning_streak(history)
    cols=st.columns(4)
    for c,label,val in zip(cols,["Practice sessions","Verified accuracy","Calculation steps","Learning streak"],[total,f"{accuracy}%",step_count,f"{streak} days"]):
        c.metric(label,val)
    st.subheader("Your learning progress")
    if history:
        df=pd.DataFrame(history)
        topic=df.groupby("topic",dropna=False).agg(attempts=("id","count"),errors=("errors","sum"),steps=("total_steps","sum")).reset_index()
        topic["accuracy"]=(100*(topic["steps"]-topic["errors"])/topic["steps"].replace(0,1)).clip(0,100).round(1)
        c1,c2=st.columns(2)
        with c1: st.plotly_chart(px.bar(topic,x="topic",y="accuracy",range_y=[0,100],title="Recorded accuracy by topic"),width="stretch")
        with c2: st.plotly_chart(px.pie(df,names="topic",title="Practice sessions by topic"),width="stretch")
        st.subheader("Recent activity")
        st.dataframe(df[["created_at","problem","topic","errors"]].head(5),width="stretch",hide_index=True)
        findings,_=misconception_report(history)
        if findings:
            st.subheader("Recommended focus")
            for f in findings[:3]:
                st.warning(f"**{f['category']}** — {f['tip']}")
    else:
        st.info("Your dashboard will populate as you solve and review questions.")
        st.write("Start with the Math Solver, try a question from the library, or upload a handwritten problem.")
    st.subheader("Daily mathematics challenge")
    q=QUESTIONS[4]
    st.write(q[2])
    st.button("Try this challenge", on_click=_open_in_solver, args=(q[2],))
    st.divider()
    render_quick_solver("Quick Math Solver", state_prefix="dash")

if page=="Dashboard":
    dashboard()

elif page=="Math Solver & Reviewer":
    st.title("🧮 Math Solver & Reviewer")
    st.caption("Solve a question from scratch or review your own working.")
    tab1,tab2=st.tabs(["Solve my question","Review my working"])
    with tab1:
        st.session_state.setdefault("solver_question", "")
        mode=st.radio("Input type",["Natural Language","Mathematical Expression"],horizontal=True,key="solver_mode")
        question=st.text_area("Enter a mathematical question or expression",height=100,key="solver_question",placeholder="Example: A shopkeeper buys a product for ₹800 and sells it for ₹1,000. Find profit and profit percentage.")
        if st.button("Solve step by step",type="primary",key="solver_submit_btn"):
            solve_and_record(question, mode, state_prefix="solver")
        elif st.session_state.get("solver_solution"):
            render_solution(st.session_state["solver_solution"], key_prefix="solver")
    with tab2:
        problem=st.text_input("Original question",placeholder="Enter the question")
        working=st.text_area("Paste your working, one calculation per line",height=150,placeholder="1000 - 800 = 200\n(200 / 800) * 100 = 25")
        if st.button("Review my calculations"):
            parsed=parse_solution(problem,working)
            if not parsed["steps"]:
                st.warning("No calculation lines were detected. Use the format expression = result, for example 1000 - 800 = 200.")
            else:
                checks=verify_steps(parsed["steps"])
                replay=build_replay(parsed.get("all_items", parsed["steps"]), checks)
                err_rows=[r for r in checks if r["status"]=="error"]
                ok_rows=[r for r in checks if r["status"]=="correct"]
                unv_rows=[r for r in checks if r["status"]=="unverifiable"]

                if not err_rows and not unv_rows:
                    st.success(f"All {len(checks)} calculation step(s) are arithmetically correct.")
                else:
                    first_bad = next((r["step_id"] for r in checks if r["status"] in ("error", "unverifiable")), None)
                    msg = f"Checked {len(checks)} calculation step(s): {len(ok_rows)} correct, {len(err_rows)} error(s)"
                    if unv_rows:
                        msg += f", {len(unv_rows)} unverifiable"
                    if first_bad is not None:
                        msg += f". First issue found at Step {first_bad}."
                    if err_rows:
                        st.error(msg)
                    else:
                        st.warning(msg)

                st.markdown("### Step-by-step working review")
                for item in replay:
                    sid = item["step_id"]
                    title = item["title"]
                    with st.container(border=True):
                        if item["kind"] == "given":
                            st.markdown(f"**Step {sid} · Given — {title}**")
                            st.info(item["submitted"])
                        elif item["status"] == "correct":
                            st.markdown(f"**Step {sid} · {title}**")
                            if item.get("depends_on_earlier_error"):
                                st.warning(f"Carry-over notice: {item['reason']}")
                            else:
                                st.success(f"{item['submitted']} — Correct ({item['expression']} = {item['actual_display']})")
                        elif item["status"] == "error":
                            st.markdown(f"**Step {sid} · {title} — Incorrect**")
                            st.error(item["reason"])
                            st.markdown(f"- **You wrote:** `{item['submitted']}`")
                            st.markdown(f"- **Correct calculation:** `{item['expression']} = {item['actual_display']}`")
                            if item.get("error_category"):
                                st.markdown(f"- **What went wrong ({item['error_category']}):** {item['tip']}")
                        else:
                            st.markdown(f"**Step {sid} · {title} — Needs clarification**")
                            st.warning(f"{item['submitted']} — {item['reason']}")
                            if item.get("tip"):
                                st.caption(item["tip"])

                if problem.strip():
                    try:
                        expected_sol = solve_question(problem, "Natural Language")
                        st.markdown("### Comparison with original question")
                        expected_ans = str(expected_sol.get("final_answer", ""))
                        last_val = parsed.get("final_answer")
                        if err_rows:
                            st.info(f"Expected answer for the original question: **{expected_ans}** (your final line gave `{last_val}`).")
                        else:
                            st.success(f"Expected answer for the original question: **{expected_ans}**")
                        with st.expander("View full step-by-step solution for the original question", expanded=bool(err_rows)):
                            for idx_s, s in enumerate(expected_sol.get("steps", []), 1):
                                st.markdown(f"**Step {idx_s}: {s.get('title','Calculation')}** — `{s.get('calculation','')}`")
                            st.success(f"Final answer: {expected_ans}")
                    except Exception:
                        pass

                category = err_rows[0]["error_category"] if err_rows and err_rows[0].get("error_category") else "Arithmetic"
                save_attempt(user_id,problem,working,"Arithmetic",len(checks),
                             len(err_rows),
                             len(unv_rows),category,checks)

elif page=="Handwritten Analyzer":
    st.title("✍️ Handwritten & Printed Question Analyzer")
    st.write("Upload a clear image of a printed or handwritten mathematics question.")
    api_key_input = st.text_input(
        "Optional OpenAI API key (for handwritten or complex equation OCR)",
        type="password",
        key="ocr_api_key",
        placeholder="Leave blank to use built-in local Windows OCR for printed text",
    )
    uploaded=st.file_uploader("Upload JPG or PNG",type=["png","jpg","jpeg"])
    if uploaded:
        sig = (uploaded.name, uploaded.size)
        if st.session_state.get("ocr_file_sig") != sig:
            st.session_state.ocr_file_sig = sig
            st.session_state.pop("ocr_text", None)
            st.session_state.pop("ocr_attempted", None)
            st.session_state.pop("ocr_solution", None)
        st.image(uploaded,caption="Uploaded question",width="stretch")
        if st.button("Extract mathematical text"):
            text,msg=read_handwritten_solution(uploaded.getvalue(),uploaded.type or "image/png", api_key=api_key_input or None)
            st.session_state.ocr_text=text or ""
            st.session_state.ocr_attempted=True
            st.info(msg)
        if st.session_state.get("ocr_attempted") or st.session_state.get("ocr_text"):
            extracted=st.text_area("Confirm or edit extracted text",key="ocr_text",height=120)
            if st.button("Solve extracted question"):
                solve_and_record(extracted, "Natural Language", state_prefix="ocr")
            elif st.session_state.get("ocr_solution"):
                render_solution(st.session_state["ocr_solution"], key_prefix="ocr")
    st.caption("Uses local Windows OCR for printed text when no OPENAI_API_KEY is configured in .env or entered above.")

elif page=="Question Library":
    st.title("📚 Question Library")
    topics=sorted(set(q[0] for q in QUESTIONS))
    topic=st.selectbox("Choose topic",["All topics"]+topics)
    difficulty=st.selectbox("Difficulty",["All","Easy","Medium","Hard"])
    filtered=[q for q in QUESTIONS if (topic=="All topics" or q[0]==topic) and (difficulty=="All" or q[1]==difficulty)]
    for i,q in enumerate(filtered):
        with st.container(border=True):
            st.caption(f"{q[0]} · {q[1]}")
            st.write(q[2])
            st.button("Use this question", key=f"q_{i}", on_click=_open_in_solver, args=(q[2],))

elif page=="Error Investigation":
    st.title("🔎 Error Investigation")
    if not history: st.info("Your error investigation will appear after you submit your working for review.")
    else:
        errors=[x for x in history if x["errors"] or x["unverifiable"]]
        if not errors: st.success("No recorded calculation errors. Keep practising!")
        for row in errors[:20]:
            with st.expander(f"{row['created_at']} · {row['topic']} · {row['errors']} error(s)"):
                st.write(row["problem"])
                st.write(row["solution"])

elif page=="My Learning Profile":
    st.title("🎯 My Learning Profile")
    findings,message=misconception_report(history)
    st.write(message)
    if findings:
        st.dataframe(pd.DataFrame(findings),width="stretch",hide_index=True)
    else: st.info("Complete some practice sessions to build your learning profile.")

elif page=="Adaptive Practice":
    st.title("🧠 Adaptive Practice")
    findings,_=misconception_report(history)
    if findings:
        target=findings[0]["category"]
        st.info(f"Suggested focus: {target}")
        candidates=[q for q in QUESTIONS if q[0].lower()==target.lower()]
    else:
        candidates=QUESTIONS
        st.info("No weak topic identified yet. Start with a mixed practice question.")
    if candidates:
        q=st.selectbox("Practice question",[x[2] for x in candidates])
        st.button("Send to solver", on_click=_open_in_solver, args=(q,))

elif page=="Learning History":
    st.title("📈 Learning History")
    if history:
        df=pd.DataFrame(history)
        st.dataframe(df[["created_at","problem","topic","total_steps","errors","unverifiable"]],width="stretch",hide_index=True)
        st.download_button("Download history CSV",df.to_csv(index=False).encode("utf-8"),"mathreview_history.csv","text/csv")
    else: st.info("No saved attempts yet.")

elif page=="Teacher Analytics":
    st.title("👩‍🏫 Teacher Analytics")
    attempts=get_attempts(None,1000)
    students=[x for x in all_users if x["role"]=="student"]
    c1,c2,c3=st.columns(3)
    c1.metric("Registered students",len(students)); c2.metric("Attempts",len(attempts)); c3.metric("Recorded errors",sum(x["errors"] for x in attempts))
    if attempts:
        df=pd.DataFrame(attempts)
        st.dataframe(df[["created_at","student_name","student_email","problem","topic","errors"]],width="stretch",hide_index=True)
        st.plotly_chart(px.bar(df.groupby("student_name").agg(attempts=("id","count"),errors=("errors","sum")).reset_index(),
                               x="student_name",y="attempts",color="errors",title="Student practice activity"),width="stretch")

elif page=="Question Management":
    st.title("📝 Question Management")
    st.write("Current built-in question bank")
    st.dataframe(pd.DataFrame(QUESTIONS,columns=["Topic","Difficulty","Question","Expression","Answer"]),width="stretch",hide_index=True)
    qcsv=pd.DataFrame(QUESTIONS,columns=["Topic","Difficulty","Question","Expression","Answer"]).to_csv(index=False).encode()
    st.download_button("Download question bank CSV",qcsv,"mathreview_question_bank.csv","text/csv")

st.divider()
st.caption("MathReview AI · Educational support prototype · Verify important work independently.")
