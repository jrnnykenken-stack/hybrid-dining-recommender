# 🍽️ 混合式 AI 餐飲大數據推薦系統（課堂實作專案）
## 1. 專案背景與教學目標
在生成式 AI （ LLM ）普及的時代，直接將「 ** 四人聚餐、每
人預算 800 元、需含壽星優惠 ** 」丟給通用聊天機器人，常
會遇到 ** 數學折算錯誤（幻覺） ** 、 ** 忽略人數門檻 ** 或
** 優惠資訊過期 ** 等問題。
本專案展示企業界標準的 **Hybrid AI （混合式人工智慧） **
架構：
1. ** 第一層（確定性大數據引擎） ** ：使用 Python Pandas
執行硬性條件過濾（ Hard Constraints ）、壽星折扣動態折算
（如「四人同行一人免費」自動換算為 75 折）與多準則加權
評分。
2. ** 第二層（ RAG 語意生成層） ** ：將第一層算出的精準結
果餵給 LLM （ Gemini ），在「零幻覺」的前提下生成具溫度
的推薦文案。
3. ** 第三層（四方 AI 工具基準評比） ** ：將自建系統與
**Antigravity** 、 **ChatGPT** 、 **Muse** 在相同測試案例
下的表現進行結構化對照。
## 2. 環境建置與執行步驟（ Windows 11 + VS Code ）
### 步驟一：建立虛擬環境與安裝套件
開啟 VS Code 終端機（ PowerShell ），依序執行以下指令：
```powershell
# 1. 建立 Python 虛擬環境
python -m venv .venv
# 2. 啟動虛擬環境（若遇執行原則阻擋，請先執行 Set-
ExecutionPolicy -Scope Process -ExecutionPolicy Bypass ）
.\.venv\Scripts\Activate.ps1
# 3. 安裝專案所需套件
pip install -r requirements.txt