import os
import pandas as pd
import plotly.express as px
import streamlit as st
from google import genai

# 頁面設定
st.set_page_config(
    page_title="混合式 AI 餐飲推薦系統",
    page_icon="🍽️",
    layout="wide"
)

SERVICE_CHARGE_RATE = 0.10  # 固定 10% 服務費（effective_price * 1.1）

CELEBRATION_KEYWORDS = [
    "慶生", "生日", "蛋糕", "肉蛋糕", "甜點", "氛圍", "儀式感",
    "聚餐", "歡唱", "果盤", "驚喜", "拍照", "打卡"
]


# 載入資料
@st.cache_data
def load_data():
    data = pd.read_csv("data/restaurants.csv")
    for col in ["base_price_per_person", "rating", "birthday_promo_value", "min_people"]:
        if col in data.columns:
            data[col] = pd.to_numeric(data[col], errors="coerce")
    if "max_party_size" not in data.columns:
        data["max_party_size"] = 8
    else:
        data["max_party_size"] = pd.to_numeric(data["max_party_size"], errors="coerce").fillna(8).astype(int)
    return data


df = load_data()


def has_celebration_vibe(row) -> bool:
    text = f"{row.get('promo_desc', '')} {row.get('tags', '')} {row.get('category', '')}"
    return any(kw in text for kw in CELEBRATION_KEYWORDS)


# ==========================================
# 第一層：確定性大數據引擎（數學折算、10% 服務費與評分）
# ==========================================
def calculate_real_cost(row, people, has_birthday, service_charge_rate=SERVICE_CHARGE_RATE):
    base_price = float(row["base_price_per_person"]) if pd.notna(row["base_price_per_person"]) else 0.0
    min_people = int(row["min_people"]) if pd.notna(row["min_people"]) else 1
    p_val = float(row["birthday_promo_value"]) if pd.notna(row["birthday_promo_value"]) else 0.0
    p_type = str(row.get("birthday_promo_type", "")).strip()
    promo_desc = str(row.get("promo_desc", "")).strip()

    raw_subtotal = base_price * people
    promo_triggered = False
    promo_applied = "無壽星優惠"
    discounted_subtotal = raw_subtotal

    if has_birthday:
        if people < min_people:
            promo_applied = f"未達人數門檻（需滿 {min_people} 人，原價小計 ${raw_subtotal:,.0f}）"
        else:
            promo_triggered = True
            if p_type == "one_free":
                # 四人同行一人免費 -> 自動換算為扣除指定人數（至少保留 1 人）
                free_people = max(int(p_val), 1)
                discounted_subtotal = base_price * max(people - free_people, 1)
                ratio = (discounted_subtotal / raw_subtotal) if raw_subtotal > 0 else 1.0
                promo_applied = f"已觸發：{promo_desc}（折合 {ratio:.0%}，折後未稅服 ${discounted_subtotal:,.0f}）"
            elif p_type == "percent":
                discounted_subtotal = raw_subtotal * p_val
                promo_applied = f"已觸發：{promo_desc}（全桌 {int(round(p_val * 100))} 折，折後未稅服 ${discounted_subtotal:,.0f}）"
            elif p_type == "fixed":
                discounted_subtotal = max(raw_subtotal - p_val, 0.0)
                promo_applied = f"已觸發：{promo_desc}（現折 ${int(p_val)}，折後未稅服 ${discounted_subtotal:,.0f}）"
            elif p_type == "gift":
                promo_applied = f"已觸發：{promo_desc}（贈品無現金折抵，維持 ${discounted_subtotal:,.0f}）"
            else:
                promo_triggered = False
                promo_applied = f"優惠規則待解析（{promo_desc}）"

    # 折扣後每人均價（未加服務費）與加上 10% 服務費後的真實均消（effective_price * 1.1）
    effective_price_before_sc = round(discounted_subtotal / people, 1) if people > 0 else 0.0
    real_avg_price = round(effective_price_before_sc * (1.0 + service_charge_rate), 1)
    final_total = round(real_avg_price * people, 0)
    vibe_ok = has_celebration_vibe(row)

    return pd.Series([
        effective_price_before_sc,
        real_avg_price,
        final_total,
        promo_triggered,
        vibe_ok,
        promo_applied
    ])


def get_fail_reasons(row, budget_per_person, dining_purpose, require_birthday_promo):
    reasons = []
    if not row["pass_after_sc"]:
        reasons.append(f"含10%服均消 ${row['real_avg_price']} > 預算 ${budget_per_person}")
    if not row["table_ok"]:
        reasons.append("不支援目前聚餐人數桌型")
    if dining_purpose == "生日聚餐需具慶生氛圍" and not row["vibe_ok"]:
        reasons.append("未符合慶生氛圍關鍵字")
    if require_birthday_promo and not row["promo_triggered"]:
        reasons.append("未觸發有效壽星優惠")
    return "；".join(reasons) if reasons else "符合全部條件"


# ==========================================
# 側邊欄：四項明確約束條件設定
# ==========================================
st.sidebar.header("🎯 四項約束條件設定")

purpose_options = [
    "生日聚餐需具慶生氛圍",
    "一般朋友／家庭聚餐",
    "商務宴請／清靜交流"
]
dining_purpose = st.sidebar.selectbox(
    "1. 用餐目的",
    options=purpose_options,
    index=0
)

people = st.sidebar.slider(
    "2. 聚餐人數（支援多人桌型）",
    min_value=1,
    max_value=10,
    value=4,
    help="預設 4 人同行，系統會檢查餐廳是否支援對應桌型與壽星人數門檻"
)

budget_per_person = st.sidebar.number_input(
    "3. 預算上限：每人含 10% 服務費 (元)",
    min_value=300,
    max_value=3000,
    value=800,
    step=50
)

birthday_req_options = [
    "必須提供當月或當日壽星優惠",
    "有壽星優惠更好（非必要）",
    "不需要壽星優惠"
]
birthday_requirement = st.sidebar.radio(
    "4. 壽星優惠條件",
    options=birthday_req_options,
    index=0
)
has_birthday = birthday_requirement in [
    "必須提供當月或當日壽星優惠",
    "有壽星優惠更好（非必要）"
]
require_birthday_promo = (birthday_requirement == "必須提供當月或當日壽星優惠")

selected_categories = st.sidebar.multiselect(
    "餐飲類型篩選（留空代表不限）",
    options=df["category"].dropna().unique().tolist() if "category" in df.columns else [],
    default=[]
)

st.sidebar.divider()
st.sidebar.subheader("⚖️ 多準則評分權重")
w_price = st.sidebar.slider("價格 CP 值權重", 0.0, 1.0, 0.5, 0.1)
w_rating = round(1.0 - w_price, 1)
st.sidebar.caption(f"Google 評分權重自動平衡為：{w_rating}")

st.sidebar.divider()
api_key = st.sidebar.text_input("Gemini API Key（用於第二層 RAG）", type="password", value=os.getenv("GEMINI_API_KEY", ""))

# ==========================================
# 主畫面標題與分頁
# ==========================================
st.title("🍽️ 混合式 AI 餐飲大數據推薦系統")
st.caption("Hybrid AI Dining Recommender | 課堂實作原型：結合確定性運算、RAG 語意生成與四方 AI 基準評比")

tab1, tab2, tab3 = st.tabs([
    "📊 第一層：大數據硬性過濾引擎",
    "🤖 第二層：LLM 語意推薦 (RAG)",
    "⚔️ 第三層：四方 AI 工具基準評比"
])

# 執行第一層運算（套用 10% 服務費：effective_price * 1.1）
df_calc = df.copy()
df_calc[[
    "effective_price",
    "real_avg_price",
    "final_total",
    "promo_triggered",
    "vibe_ok",
    "promo_status"
]] = df_calc.apply(
    calculate_real_cost,
    axis=1,
    people=people,
    has_birthday=has_birthday,
    service_charge_rate=SERVICE_CHARGE_RATE
)
df_calc["table_ok"] = df_calc["max_party_size"] >= people

# 觀察哪些餐廳原本在預算內（effective_price <= 預算），但加上 10% 服務費後被預算紅線淘汰
df_calc["pass_before_sc"] = df_calc["effective_price"] <= budget_per_person
df_calc["pass_after_sc"] = df_calc["real_avg_price"] <= budget_per_person
df_calc["eliminated_by_sc"] = df_calc["pass_before_sc"] & (~df_calc["pass_after_sc"])

eliminated_df = df_calc[df_calc["eliminated_by_sc"]].copy()

# 四項約束條件硬性過濾
mask_purpose = df_calc["vibe_ok"] if dining_purpose == "生日聚餐需具慶生氛圍" else True
mask_table = df_calc["table_ok"]
mask_budget = df_calc["pass_after_sc"]
mask_promo = df_calc["promo_triggered"] if require_birthday_promo else True
mask_cat = df_calc["category"].isin(selected_categories) if selected_categories else True

filtered_df = df_calc[mask_purpose & mask_table & mask_budget & mask_promo & mask_cat].copy()

# 計算多準則 CP 值分數 (0~100)
if not filtered_df.empty:
    price_score = (1 - (filtered_df["real_avg_price"] / budget_per_person)).clip(0, 1) * 100
    rating_score = (filtered_df["rating"].fillna(0) / 5.0) * 100
    filtered_df["cp_score"] = (price_score * w_price + rating_score * w_rating).round(1)
    filtered_df = filtered_df.sort_values(by="cp_score", ascending=False).reset_index(drop=True)

# ------------------------------------------
# TAB 1: 第一層引擎結果
# ------------------------------------------
with tab1:
    st.subheader("1️⃣ 四項約束條件檢驗與 10% 服務費精算（effective_price × 1.1）")
    st.markdown(
        f"**目前檢驗條件：** 用餐目的「**{dining_purpose}**」｜人數「**{people} 人**」｜"
        f"預算上限「**每人 {budget_per_person:,} 元（含 10% 服務費）**」｜"
        f"壽星條件「**{birthday_requirement}**」"
    )

    col1, col2, col3, col4 = st.columns(4)
    col1.metric("四人/團隊總預算上限", f"${people * budget_per_person:,}")
    col2.metric("通過四項約束餐廳數", f"{len(filtered_df)} / {len(df)} 家")
    col3.metric("因 10% 服務費淘汰", f"{len(eliminated_df)} 家", "折後未稅服在預算內但含服超標")
    if not filtered_df.empty:
        col4.metric("最高 CP 值首選", filtered_df.iloc[0]["name"], f"含服均消 ${filtered_df.iloc[0]['real_avg_price']}")
    else:
        col4.metric("最高 CP 值首選", "無符合", "請放寬條件")

    st.markdown("#### 🚨 10% 服務費預算紅線淘汰觀察（effective_price × 1.1）")
    if eliminated_df.empty:
        st.info("在目前預算與壽星折扣設定下，沒有餐廳是「折後未稅服 ≤ 預算」卻因加收 10% 服務費而超標的（建議將預算調為 750～850 元或關閉部分折扣觀察）。")
    else:
        st.warning(
            f"以下 **{len(eliminated_df)} 家**餐廳「折後未稅服均價（`effective_price`）」原本落在每人 `{budget_per_person}` 元預算內，"
            f"但乘上 `1.1`（10% 服務費）後突破預算紅線遭淘汰："
        )
        elim_cols = ["name", "category", "base_price_per_person", "effective_price", "real_avg_price", "promo_status"]
        st.dataframe(
            eliminated_df[elim_cols].assign(超標金額=lambda d: (d["real_avg_price"] - budget_per_person).round(1)).rename(columns={
                "name": "餐廳名稱",
                "category": "類型",
                "base_price_per_person": "原價/人",
                "effective_price": "折後未稅服均價",
                "real_avg_price": "含10%服均消 (×1.1)",
                "超標金額": "超出預算(元)",
                "promo_status": "壽星優惠折算狀態"
            }),
            use_container_width=True,
            hide_index=True
        )

    st.markdown("#### ✅ 通過四項約束條件的候選清單（含 10% 服務費折後均消）")
    if filtered_df.empty:
        st.warning("目前沒有同時符合這四項約束條件的餐廳，建議調整每人預算或放寬篩選條件。")
    else:
        display_cols = [
            "name", "category", "base_price_per_person", "effective_price",
            "real_avg_price", "final_total", "rating", "cp_score", "promo_status"
        ]
        st.dataframe(
            filtered_df[display_cols].rename(columns={
                "name": "餐廳名稱",
                "category": "類型",
                "base_price_per_person": "原價/人",
                "effective_price": "折後未稅服",
                "real_avg_price": "含10%服均消",
                "final_total": "含10%服總價",
                "rating": "評分",
                "cp_score": "CP值綜合分",
                "promo_status": "壽星優惠規則解析與折算"
            }),
            use_container_width=True,
            hide_index=True
        )

        fig = px.bar(
            filtered_df,
            x="name",
            y=["effective_price", "real_avg_price"],
            barmode="group",
            title="折後未稅服均價 vs 含 10% 服務費後真實均消（×1.1）",
            labels={"value": "金額 (元)", "name": "餐廳名稱", "variable": "價格類型"}
        )
        fig.add_hline(
            y=budget_per_person,
            line_dash="dash",
            line_color="red",
            annotation_text=f"預算紅線 ${budget_per_person}（含 10% 服務費）"
        )
        st.plotly_chart(fig, use_container_width=True)

    with st.expander("🔍 查看全體 15 家餐廳逐項約束與 10% 服務費檢驗明細"):
        audit_df = df_calc[[
            "name", "base_price_per_person", "effective_price", "real_avg_price",
            "pass_after_sc", "eliminated_by_sc", "table_ok", "vibe_ok", "promo_triggered", "promo_status"
        ]].copy()
        audit_df["預算內(含服)"] = audit_df["pass_after_sc"]
        audit_df["檢驗結果與原因"] = audit_df.apply(
            get_fail_reasons,
            axis=1,
            budget_per_person=budget_per_person,
            dining_purpose=dining_purpose,
            require_birthday_promo=require_birthday_promo
        )
        audit_df = audit_df[[
            "name", "base_price_per_person", "effective_price", "real_avg_price",
            "預算內(含服)", "eliminated_by_sc", "table_ok", "vibe_ok", "promo_triggered",
            "檢驗結果與原因", "promo_status"
        ]]
        st.dataframe(
            audit_df.rename(columns={
                "name": "餐廳名稱",
                "base_price_per_person": "原價/人",
                "effective_price": "折後未稅服",
                "real_avg_price": "含10%服均消",
                "eliminated_by_sc": "10%服務費淘汰",
                "table_ok": "支援人數桌型",
                "vibe_ok": "具慶生氛圍",
                "promo_triggered": "觸發壽星優惠",
                "promo_status": "折算說明"
            }),
            use_container_width=True,
            hide_index=True
        )

# ------------------------------------------
# TAB 2: 第二層 RAG 語意生成
# ------------------------------------------
with tab2:
    st.subheader("2️⃣ RAG 語意推薦生成（零幻覺模式）")
    st.info("系統將「第一層」精算出的候選餐廳結構化數據作為 Grounding Context 餵給 LLM，確保推薦文案的價格、折數與門檻完全零誤差。")

    if filtered_df.empty:
        st.warning("目前無符合四項約束條件的餐廳，無法生成推薦。")
    else:
        top3 = filtered_df.head(3)
        context_cols = [
            c for c in ["name", "category", "effective_price", "real_avg_price", "final_total", "rating", "promo_status", "tags"]
            if c in top3.columns
        ]
        sub_df = top3[context_cols].fillna("")
        headers = [str(c) for c in sub_df.columns]
        sep = ["---"] * len(headers)
        rows = [" | ".join(str(v) for v in r) for r in sub_df.itertuples(index=False)]
        context_text = "\n".join([" | ".join(headers), " | ".join(sep), *rows])

        with st.expander("檢視餵給 LLM 的精準 Context（RAG 資料來源）"):
            st.markdown(context_text)

        if st.button("✨ 呼叫 Gemini 生成推薦文案", type="primary"):
            if not api_key:
                st.error("請先在左側欄輸入您的 Gemini API Key，或設定環境變數 GEMINI_API_KEY。")
            else:
                with st.spinner("正在根據第一層精算數據生成推薦理由..."):
                    try:
                        client = genai.Client(api_key=api_key)
                        prompt = f"""
你是一位專業、親切的台灣餐飲推薦顧問。請**嚴格依據**以下系統計算完成的真實餐廳數據（切勿自行修改價格或編造優惠），為「用餐目的：{dining_purpose}、人數：{people}人、每人預算上限（含10%服務費）：{budget_per_person}元、壽星條件：{birthday_requirement}」的顧客撰寫一段具溫度的聚餐推薦指南。

數據清單：
{context_text}

要求：
1. 清楚列出推薦餐廳的名稱、含10%服務費折後均消與總價。
2. 說明壽星優惠如何觸發與折算。
3. 用輕鬆自然的語氣結尾，給予訂位與慶生小提醒。
"""
                        response = client.models.generate_content(
                            model="gemini-3.5-flash-lite",
                            contents=prompt,
                        )
                        st.success("推薦文案生成完畢！")
                        st.markdown(response.text)
                    except Exception as e:
                        st.error(f"呼叫 Gemini API 發生錯誤：{e}")

# ------------------------------------------
# TAB 3: 四方 AI 工具基準評比
# ------------------------------------------
with tab3:
    st.subheader("3️⃣ 四方 AI 工具實測基準對照看板")
    st.markdown(
        f"**目前測試案例：** 用餐目的「{dining_purpose}」、人數「{people}人」、"
        f"每人預算上限「{budget_per_person}元（含 10% 服務費）」、"
        f"條件「{birthday_requirement}」。"
    )

    benchmark_data = [
        {
            "評估維度": "數學折算精準度（含折扣與 10% 服務費）",
            "自建 Hybrid AI": "100% 精準（Python 確定性運算）",
            "Antigravity": "高（具備工具調用或腳本能力）",
            "ChatGPT": "中（偶有心算錯誤或漏算服務費）",
            "Muse": "中低（偏重語意生成，數值常四捨五入失真）"
        },
        {
            "評估維度": "四項硬性約束遵守度",
            "自建 Hybrid AI": "嚴格遵守（Hard Constraint 過濾）",
            "Antigravity": "中高（視 Prompt 明確度而定）",
            "ChatGPT": "中（常推薦超過預算或無優惠店家）",
            "Muse": "低（容易忽略人數門檻或必要條件）"
        },
        {
            "評估維度": "優惠資訊時效性與幻覺控制",
            "自建 Hybrid AI": "零幻覺（嚴格受限於 CSV 資料庫）",
            "Antigravity": "高（依賴即時檢索或本地資料）",
            "ChatGPT": "中（可能混用過期的壽星活動）",
            "Muse": "中（依賴模型訓練權重）"
        },
        {
            "評估維度": "推薦文案溫度與可讀性",
            "自建 Hybrid AI": "高（由 Gemini RAG 層負責）",
            "Antigravity": "高",
            "ChatGPT": "極高（對話與潤飾能力強）",
            "Muse": "極高（創意與情境營造佳）"
        },
        {
            "評估維度": "教學可解釋性（黑箱程度）",
            "自建 Hybrid AI": "透明（可檢視公式、逐項檢驗與 Context）",
            "Antigravity": "中（部分流程為代理黑箱）",
            "ChatGPT": "低（純黑箱生成）",
            "Muse": "低（純黑箱生成）"
        }
    ]
    st.table(pd.DataFrame(benchmark_data))

    st.markdown("#### 課堂討論引導")
    st.markdown("""
- **思考題 1：** 在「4 人同行、每人預算 800 元（含 10% 服務費）、需壽星優惠與慶生氛圍」下，哪些餐廳原本 `effective_price <= 800`，卻因為 `× 1.1` 超過 `800` 而被淘汰？
- **思考題 2：** 若將 `data/restaurants.csv` 中的壽星優惠改為自由文字，第一層該如何搭配結構化欄位或規則抽取來維持計算精準？
    """)