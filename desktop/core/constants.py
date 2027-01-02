# -*- coding: utf-8 -*-
"""公共业务与协议常量（零个人凭据）。"""

BASE = "https://simp.csuft.edu.cn"
CAS = "https://cas.csuft.edu.cn"
SERVICE = BASE + "/api/flySource-cas/casLogin"

REC_PATH = "/api/flySource-yxgl/dormSignRecord/getOne"
TASK_PATH = "/api/flySource-yxgl/dormSignTask/getTaskByIdForApp"
SIGN_PATH = "/api/flySource-yxgl/dormSignRecord/stuSign"
OAUTH_PATH = "/api/flySource-auth/oauth/token"
OPENID_PATH = "/api/flySource-base/openApi/getOpenidByJsCode"

TASK_ID = "45f90f7a3a61ccd4e35611bb59ed7f25"

# 网页端客户端级公共 Basic 凭据（与 CheckinApp/Secrets.java 一致）
WEB_BASIC = "Basic Zmx5U291cmNlOkZseVNvdXJjZV9TREVLT0ZTSURGODIzMjlGOHNkODcyM2RTODdEQVM="
# 小程序客户端级公共 Basic 凭据（取自公开小程序包）
WXAPP_BASIC = "Basic Zmx5c291cmNlX3dpc2Vfd3hhcHA6REE3ODhhc2RVRGpuYXNkX2ZseXNvdXJjZV93eGFwcGRzZGFkREFJVWl1d3Fl"

# 浏览器与小程序 UA
WEB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/144.0.0.0 Safari/537.36"
)
WXAPP_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36 MicroMessenger/7.0.20.1781"
    " MiniProgramEnv/Windows WindowsWechat/WMPF"
)

FP_VISITOR_ID = "b15ed00ae1fe7a9ed6f67e4744ae4fef"

# 两级随机坐标原点（学校宿舍登记点公共常量）与半径
ORIGIN_LAT = 28.1310823200672
ORIGIN_LNG = 112.994627660259
R1_M = 300.0
R2_M = 500.0
M_PER_DEG_LAT = 111320.0

# 每日打卡窗口与班次（北京时间）
WINDOW_START_MIN = 21 * 60
WINDOW_END_MIN = 22 * 60 + 30
SLOTS = (21 * 60 + 5, 21 * 60 + 35, 22 * 60 + 5, 22 * 60 + 25)
RECHECK_MIN = 22 * 60 + 35
CATCHUP_END_MIN = 23 * 60 + 59
