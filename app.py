# =============================================================
#  ダイエット応援アプリ（ログイン機能 + Supabase保存版 + ゲストモード）
# -------------------------------------------------------------

import os
import datetime
import math
import dotenv
import streamlit as st
import pandas as pd
import altair as alt
from supabase import create_client, Client

# .envの読み込み
dotenv.load_dotenv()

url: str = os.getenv("SUPABASE_URL")
key: str = os.getenv("SUPABASE_KEY")

if not url or not key:
    raise ValueError("SUPABASE_URL または SUPABASE_KEYが設定されていません。")


def get_supabase_client() -> Client:
    # 注意: st.cache_resourceで使い回すと、複数ユーザーが同じアプリを使ったときに
    # 認証状態（誰のセッションか）を奪い合ってしまうため、あえて毎回生成する。
    # create_client自体はネットワーク通信を伴わない軽い処理なのでコストは小さい。
    return create_client(url, key)


supabase: Client = get_supabase_client()

st.set_page_config(
    page_title="ダイエット応援アプリ v3",
    page_icon="🎈",
    layout="wide",
    initial_sidebar_state="expanded",
)

SETTINGS_TABLE = "settings"  # 列: user_id(PK), start_weight, goal, deadline, start_date
LOGS_TABLE = "logs"  # 列: user_id, date, weight


# =============================================================
# 認証まわり
# =============================================================


def restore_session():
    """st.session_stateに保存済みのトークンがあれば、Supabaseクライアントの
    認証状態に復元する（Streamlitはrerunのたびにスクリプト全体を再実行するため、
    session_stateだけがブラウザセッションをまたいで生き残る）。

    アクセストークンは短時間（既定では1時間程度）で失効するため、
    set_session()がrefresh_tokenを使って自動更新した「最新の」トークンを
    session_stateに書き戻し、そのトークンをpostgrestクライアントにも渡す。
    古い（失効済みの）トークンをpostgrest側に渡し続けると、RLSがauth.uid()を
    認識できずinsert/update/selectが拒否される。"""
    if "access_token" in st.session_state and "refresh_token" in st.session_state:
        try:
            res = supabase.auth.set_session(
                st.session_state["access_token"],
                st.session_state["refresh_token"],
            )
            session = res.session if res and res.session else None
            if session is None:
                logout()
                return

            st.session_state["access_token"] = session.access_token
            st.session_state["refresh_token"] = session.refresh_token
            supabase.postgrest.auth(session.access_token)
        except Exception:
            # リフレッシュトークンも失効しているなど → ログアウト扱いにする
            logout()


def login_user(email, password):
    res = supabase.auth.sign_in_with_password({"email": email, "password": password})
    st.session_state["user"] = res.user
    st.session_state["access_token"] = res.session.access_token
    st.session_state["refresh_token"] = res.session.refresh_token
    supabase.postgrest.auth(res.session.access_token)
    st.session_state["just_logged_in"] = True


def signup_user(email, password, username):
    return supabase.auth.sign_up(
        {
            "email": email,
            "password": password,
            "options": {"data": {"username": username}},
        }
    )


def logout():
    try:
        supabase.auth.sign_out()
    except Exception:
        pass
    for k in ["user", "access_token", "refresh_token", "just_logged_in"]:
        st.session_state.pop(k, None)


def current_user():
    return st.session_state.get("user")


def get_display_name(user):
    if not user:
        return None
    metadata = getattr(user, "user_metadata", None) or {}
    return metadata.get("username") or user.email


restore_session()

user = current_user()
is_logged_in = user is not None
user_id = user.id if is_logged_in else None
display_name = get_display_name(user)


@st.dialog("ようこそ")
def show_welcome_dialog(name):
    st.markdown(f"### 🎉 {name}さん、ようこそ！")
    st.write("今日も一緒にがんばりましょう！")
    if st.button("はじめる", type="primary"):
        st.rerun()


if is_logged_in and st.session_state.pop("just_logged_in", False):
    show_welcome_dialog(display_name)


with st.sidebar:
    if is_logged_in:
        st.write(f"👤 **{display_name}** さんとしてログイン中")
        if st.button("ログアウト"):
            logout()
            st.rerun()
    else:
        st.info("ログインすると、体重を記録して目標との乖離を継続的に追跡できます。")
        with st.expander("ログイン / 新規登録", expanded=True):
            tab_login, tab_signup = st.tabs(["ログイン", "新規登録"])

            with tab_login:
                with st.form("login_form"):
                    login_email = st.text_input("メールアドレス", key="login_email")
                    login_password = st.text_input(
                        "パスワード", type="password", key="login_password"
                    )
                    submitted = st.form_submit_button("ログイン", type="primary")
                    if submitted:
                        try:
                            login_user(login_email, login_password)
                            st.rerun()
                        except Exception as e:
                            st.error(f"ログインに失敗しました: {e}")

            with tab_signup:
                with st.form("signup_form"):
                    signup_username = st.text_input("ユーザー名", key="signup_username")
                    signup_email = st.text_input("メールアドレス", key="signup_email")
                    signup_password = st.text_input(
                        "パスワード（6文字以上）",
                        type="password",
                        key="signup_password",
                    )
                    submitted_s = st.form_submit_button("新規登録")
                    if submitted_s:
                        if not signup_username.strip():
                            st.error("ユーザー名を入力してください。")
                        else:
                            try:
                                signup_user(
                                    signup_email,
                                    signup_password,
                                    signup_username.strip(),
                                )
                                st.success(
                                    "登録が完了しました。確認メールが届く設定の場合は、"
                                    "メール内リンクでの認証後にログインしてください。"
                                )
                            except Exception as e:
                                st.error(f"登録に失敗しました: {e}")

    st.divider()
    if st.button("データをリセット"):
        if is_logged_in:
            supabase.table(SETTINGS_TABLE).delete().eq("user_id", user_id).execute()
            supabase.table(LOGS_TABLE).delete().eq("user_id", user_id).execute()
        else:
            st.session_state.pop("guest_settings", None)
        st.rerun()


st.title("🎈 ダイエット応援アプリ v3")
st.write(
    "ダイエット応援アプリへようこそ！"
    "あなたがダイエットに成功するまで伴走します。"
    "今日も楽しんで、ダイエットしましょう！"
)

if not is_logged_in:
    st.caption(
        "🔓 ゲストモードで利用中：目標の計算はできますが、記録は保存されません。"
        "保存・継続追跡にはログインしてください。"
    )


def load_settings():
    if not is_logged_in:
        return st.session_state.get("guest_settings", {})

    res = (
        supabase.table(SETTINGS_TABLE)
        .select("start_weight, goal, deadline, start_date")
        .eq("user_id", user_id)
        .execute()
    )
    if not res.data:
        return {}
    row = res.data[0]
    return {k: v for k, v in row.items() if v is not None}


def save_setting(key, value):
    if not is_logged_in:
        st.session_state.setdefault("guest_settings", {})
        st.session_state["guest_settings"][key] = value
        return

    supabase.table(SETTINGS_TABLE).upsert(
        {
            "user_id": user_id,
            key: value,
        },
        on_conflict="user_id",
    ).execute()


def load_log():
    if not is_logged_in:
        return pd.DataFrame(columns=["date", "weight"])

    res = (
        supabase.table(LOGS_TABLE)
        .select("date, weight")
        .eq("user_id", user_id)
        .execute()
    )
    if not res.data:
        return pd.DataFrame(columns=["date", "weight"])

    out = pd.DataFrame(
        {
            "date": [row["date"] for row in res.data],
            "weight": [float(row["weight"]) for row in res.data],
        }
    )
    return out.sort_values("date").reset_index(drop=True)


def save_record(date_str, weight):
    if not is_logged_in:
        return
    supabase.table(LOGS_TABLE).upsert(
        {
            "user_id": user_id,
            "date": str(date_str),
            "weight": float(weight),
        },
        on_conflict="user_id,date",
    ).execute()


def show_result(message, with_balloons=False, color="#d6336c"):
    balloons = ""
    if with_balloons:
        st.balloons()
        colors = ["#ff5a5f", "#ffb400", "#4ecdc4", "#5a9bff", "#b06bff", "#ff7ac1"]
        for i in range(18):
            c = colors[i % len(colors)]
            left = (i * 5 + 3) % 100
            delay = (i % 6) * 0.25
            duration = 4 + (i % 4)
            balloons += (
                f'<div class="balloon" style="left:{left}%;background:{c};'
                f'animation-delay:{delay}s;animation-duration:{duration}s;"></div>'
            )
    css_path = os.path.join(os.path.dirname(__file__), "style.css")
    with open(css_path, encoding="utf-8") as f:
        css = " ".join(line.strip() for line in f if line.strip())
    html = (
        f"<style>{css}</style>"
        f'<div class="celebrate">{balloons}</div>'
        f'<div class="result-msg" style="color:{color}">{message}</div>'
    )
    st.markdown(html, unsafe_allow_html=True)


# 田野邉①


def make_weekly_plan(start_weight, goal, start_date, deadline):
    plan = []
    total_days = (deadline - start_date).days
    weeks = max(1, math.ceil(total_days / 7))

    for k in range(1, weeks + 1):
        target = start_weight - (start_weight - goal) * k / weeks
        w_start = start_date + datetime.timedelta(days=(k - 1) * 7)
        w_end = start_date + datetime.timedelta(days=k * 7 - 1)
        if w_end > deadline:
            w_end = deadline

        plan.append(
            {
                "週": k,
                "開始日": w_start.isoformat(),
                "終了日": w_end.isoformat(),
                "目安体重": round(target, 1),
            }
        )

    weeks = max(1, len(plan))
    return weeks, plan


def current_week_index(start_date, today, weeks):
    elapsed = (today - start_date).days
    idx = elapsed // 7 + 1
    return max(1, min(idx, weeks))


settings = load_settings()
default_start = float(settings["start_weight"]) if "start_weight" in settings else 60.0
default_goal = float(settings["goal"]) if "goal" in settings else 60.0
default_deadline = (
    datetime.date.fromisoformat(settings["deadline"])
    if "deadline" in settings
    else datetime.date.today() + datetime.timedelta(days=56)
)

st.header("①目標を設定しましょう")

col1, col2, col3 = st.columns(3)

with col1:
    start_weight_input = st.number_input(
        "開始体重（kg）", min_value=20.0, max_value=200.0, value=default_start, step=0.1
    )

with col2:
    goal_input = st.number_input(
        "目標体重（kg）", min_value=20.0, max_value=200.0, value=default_goal, step=0.1
    )

with col3:
    deadline_input = st.date_input("達成期限", value=default_deadline)


# 田野邉②

if st.button("目標プランを保存"):
    save_setting("start_weight", start_weight_input)
    save_setting("goal", goal_input)
    save_setting("deadline", deadline_input.isoformat())
    save_setting("start_date", datetime.date.today().isoformat())
    st.success("...")
    st.rerun()

st.header("② 今週の目安と週次プラン")

this_week_target = None
settings = load_settings()

# 田野邉③

needed = ["start_weight", "goal", "deadline", "start_date"]
if all(k in settings for k in needed):
    start_weight = float(settings["start_weight"])
    goal = float(settings["goal"])
    deadline = datetime.date.fromisoformat(settings["deadline"])
    start_date = datetime.date.fromisoformat(settings["start_date"])

    today = datetime.date.today()

    weeks, plan = make_weekly_plan(start_weight, goal, start_date, deadline)

    week_idx = current_week_index(start_date, today, weeks)

    this_week_target = plan[week_idx - 1]["目安体重"]

    deadline_passed = today > deadline


if this_week_target is not None:
    col1, col2, col3 = st.columns(3)

    with col1:
        st.metric("今週の目安体重", f"{this_week_target} kg")

    with col2:
        st.metric("現在の週", f"{week_idx} 週目")

    with col3:
        st.metric("全体の期間", f"{weeks} 週間")

    st.subheader("週次プラン")
    st.dataframe(pd.DataFrame(plan), use_container_width=True, hide_index=True)

    if deadline_passed:
        if is_logged_in:
            deadline_log = load_log()
            latest_weight = (
                float(deadline_log["weight"].iloc[-1])
                if not deadline_log.empty
                else None
            )

            if latest_weight is not None and latest_weight <= goal:
                st.success(
                    f"🎉 達成期限（{deadline.isoformat()}）を迎え、目標体重 {goal}kg を達成しました！"
                    "おめでとうございます。①で新しい目標と期限を設定して、次のステップに挑戦しましょう。"
                )
            else:
                st.warning(
                    f"⏰ 達成期限（{deadline.isoformat()}）を過ぎました。ここまで続けてきたこと自体が成果です。"
                    "①で開始体重・目標・新しい期限を設定し直して、引き続きチャレンジしましょう！"
                )
        else:
            st.info(
                f"⏰ 達成期限（{deadline.isoformat()}）を過ぎています。"
                "ログインすると、体重記録に基づいた達成判定が表示されます。"
            )

else:
    st.info("まず①で目標プランを保存してください。")


if is_logged_in:
    st.header("③ 体重を記録する")

    selected_date = st.date_input("記録する日付", key="record_date")
    date_str = selected_date.isoformat()

    if "deadline" in settings and selected_date > datetime.date.fromisoformat(
        settings["deadline"]
    ):
        st.warning("①で目標を設定してください。")

    today_weight_input = st.number_input(
        "その日の体重（kg）", min_value=20.0, max_value=200.0, value=66.0, step=0.1
    )

    # 田野邉④

    @st.dialog("確認ダイアログ")
    def confirm_overwrite_dialog(date_str, weight):
        st.write(f"{date_str}の記録を上書きしていいですか？")
        col_1, col_2, col_3, col_4 = st.columns(4)
        with col_2:
            if st.button("戻る", type="secondary"):
                st.rerun()
        with col_3:
            if st.button("上書きする", type="primary"):
                save_record(date_str, weight)
                st.session_state.flash_message = (
                    f"{date_str} の体重を記録しました！よくがんばりました👏"
                )
                st.session_state.show_result_for = date_str
                st.rerun()

    log = load_log()
    existing = log[log["date"] == date_str]

    if st.button("この日の体重を記録"):
        if not existing.empty:
            confirm_overwrite_dialog(date_str, today_weight_input)
        else:
            save_record(date_str, today_weight_input)
            st.session_state.flash_message = (
                f"{date_str} の体重を記録しました！よくがんばりました👏"
            )
            st.session_state.show_result_for = date_str
            st.rerun()

    if "flash_message" in st.session_state:
        st.success(st.session_state.flash_message)
        del st.session_state.flash_message

    st.header("④ これまでの記録")

    log = load_log()

    if log.empty:
        st.info("まだ記録がありません。③から記録してみましょう。")
    else:
        st.subheader("これまでの記録")

        display_log = log.copy()
        display_log["weight"] = display_log["weight"].map(lambda x: f"{x:.1f}kg")

        st.dataframe(display_log, use_container_width=True, hide_index=True)

        st.subheader("体重の推移")
        chart_df = log.copy()
        chart_df["date"] = pd.to_datetime(chart_df["date"])
        chart_df = chart_df.set_index("date")
        chart_df = chart_df.rename(columns={"weight": "体重"})

        if "goal" in settings:
            chart_df["最終目標"] = float(settings["goal"])

        if this_week_target is not None:
            chart_df["今週の目安"] = [
                plan[current_week_index(start_date, d.date(), weeks) - 1]["目安体重"]
                for d in chart_df.index
            ]

        chart_long = chart_df.reset_index().melt(
            "date", var_name="項目", value_name="値"
        )
        y_min = chart_long["値"].min()
        y_max = chart_long["値"].max()
        padding = max((y_max - y_min) * 0.1, 0.5)

        weight_chart = (
            alt.Chart(chart_long)
            .mark_line(point=True)
            .encode(
                x=alt.X(
                    "date:T",
                    title="日付",
                    axis=alt.Axis(format="%Y/%m/%d", tickCount="day"),
                ),
                y=alt.Y(
                    "値:Q",
                    title="体重（kg）",
                    scale=alt.Scale(domain=[y_min - padding, y_max + padding]),
                ),
                color=alt.Color("項目:N", title=""),
            )
        )
        st.altair_chart(weight_chart, width="stretch")

    show_for = st.session_state.get("show_result_for")
    st.session_state.show_result_for = None

    log = load_log()

    if show_for is not None and this_week_target is not None:
        date_str = show_for
        today_rows = log[log["date"] == date_str]

        if not today_rows.empty:
            today_weight = float(today_rows["weight"].iloc[0])
            record_date = datetime.date.fromisoformat(date_str)
            skip_show_result = False

            show_next_goal_toast = False

            if record_date == deadline:
                if today_weight <= goal:
                    message = f"🏆 達成期限を迎え、最終目標 {goal}kg を達成しました！お疲れ様でした！"
                    color = "#2b8a3e"
                    with_balloons = True
                else:
                    message = f"⏰ 達成期限を迎えました。最終目標 {goal}kg には届きませんでしたが、ここまでの頑張りは本物です！"
                    color = "#e8590c"
                    with_balloons = False

                show_next_goal_toast = True

            elif record_date > deadline:
                skip_show_result = True

            else:
                record_week_idx = current_week_index(start_date, record_date, weeks)
                record_target = plan[record_week_idx - 1]["目安体重"]

                past = log[log["date"] < date_str]
                achieved_before = (
                    (past["weight"] <= record_target).any() if not past.empty else False
                )
                prev_weight = float(past["weight"].iloc[-1]) if not past.empty else None

                if today_weight <= record_target and achieved_before == False:
                    message = f"🎊 初クリア！今週の目安 {record_target}kg を達成しました！素晴らしいです！"
                    color = "#e8590c"
                    with_balloons = True

                elif today_weight <= record_target and achieved_before == True:
                    message = f"🎉 今週の目安 {record_target}kg をクリア！この調子で続けましょう！"
                    color = "#2b8a3e"
                    with_balloons = True

                elif (
                    today_weight > record_target
                    and prev_weight is not None
                    and today_weight < prev_weight
                ):
                    message = (
                        "💪 目安まではあと少し！でも前回より減っています。順調です！"
                    )
                    color = "#1c7ed6"
                    with_balloons = False

                else:
                    message = f"⚠️ 今週の目安 {record_target}kg までもう少し。焦らず立て直しましょう！"
                    color = "#e8590c"
                    with_balloons = False

            if not skip_show_result:
                show_result(message, with_balloons=with_balloons, color=color)

            if show_next_goal_toast:
                st.toast(
                    "**🎯 次の目標を①で設定して、引き続きチャレンジしましょう！**",
                    icon="🎯",
                    duration="infinite",
                )

else:
    st.divider()
    st.info(
        "🔒 体重の記録・推移グラフはログイン後に利用できます。"
        "ログインすると、日々の体重を記録して目標との乖離を継続的に追跡できます。"
    )
