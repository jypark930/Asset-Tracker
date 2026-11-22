"""
utils/auth.py
Supabase 인증 관련 유틸리티 + 자동 로그인 (브라우저에 refresh token 저장, 비밀번호는 저장 안 함)
"""
import streamlit as st
from supabase import create_client, Client, ClientOptions
from dotenv import load_dotenv
import os
import base64
import extra_streamlit_components as stx
from utils.local_auth import local_storage

load_dotenv()

# Streamlit Cloud 배포 시 st.secrets → os.environ 동기화
try:
    for k, v in st.secrets.items():
        if isinstance(v, str):
            os.environ.setdefault(k, v)
except Exception:
    pass  # 로컬 환경에서는 st.secrets가 없을 수 있음

# 이메일 → 한국어 이름 매핑
EMAIL_TO_NAME = {
    "jypark930@naver.com":  "준영",
    "lovejidbs@naver.com":  "지윤",
}

# 브라우저 쿠키 컨트롤러
_COOKIE_KEY_REFRESH = "sb_refresh_token"
_COOKIE_KEY_EMAIL = "sb_user_email"

def get_cookie_manager():
    if "cookie_manager" not in st.session_state:
        st.session_state["cookie_manager"] = stx.CookieManager(key="sb_cookie_manager")
    return st.session_state["cookie_manager"]


def _once(tag: str) -> bool:
    """브라우저 저장 컴포넌트는 한 번 실행에 한 번만 그린다 (같은 key 두 번이면 Streamlit 오류).
    0_홈.py 가 실행마다 _auth_done 을 비운다."""
    done = st.session_state.setdefault("_auth_done", set())
    if tag in done:
        return False
    done.add(tag)
    return True


def get_supabase_client() -> Client:
    """접속자(브라우저 세션)마다 따로 쓰는 Supabase 클라이언트.

    예전에는 st.cache_resource 로 모든 접속자가 클라이언트 하나를 같이 썼다.
    그러면 마지막에 로그인한 사람의 토큰으로 다른 사람의 조회·저장이 실행될 수 있다.
    토큰 자동 갱신(백그라운드 스레드)은 끈다. 갱신하면 refresh token 이 바뀌는데
    스레드에서는 브라우저에 새 값을 저장할 수 없기 때문이다. 갱신은 _refresh_if_needed 가 한다.
    """
    client = st.session_state.get("_sb_client")
    if client is None:
        url = os.getenv("SUPABASE_URL", "").strip()
        key = os.getenv("SUPABASE_ANON_KEY", "").strip()
        if not url or not key:
            st.error("⚠️ Supabase 환경변수가 설정되지 않았습니다. .env 파일을 확인하세요.")
            st.stop()
        client = create_client(url, key, options=ClientOptions(auto_refresh_token=False))
        st.session_state["_sb_client"] = client
    return client


# ─── 자동 로그인 저장 (S3) ──────────────────────────────────
# 예전: 이메일·비밀번호를 Base64 로 브라우저에 1년 저장 → 브라우저를 본 사람이 비밀번호를 알 수 있었다.
# 지금: Supabase refresh token 만 저장한다. 비밀번호는 저장하지 않는다.
#   - 토큰은 쓸 때마다 새 토큰으로 바뀌므로(rotation) 바뀔 때마다 다시 저장한다.
#   - 로그아웃하면 서버에서도 토큰이 무효가 된다.
#   - 예전 방식으로 저장된 기기는 한 번만 그 값으로 로그인한 뒤 토큰으로 바꾸고 옛 값을 지운다.
_LS_KEY_RT = "sb_refresh_token"
_OLD_CRED_KEY = "sb_auto_login"
_MAX_AGE = 365 * 24 * 60 * 60


def _decode_old_cred(encoded: str) -> tuple[str, str] | None:
    """예전 방식(이메일::비밀번호 Base64) 값을 풀기. 옮겨 가는 동안에만 쓴다."""
    try:
        raw = base64.b64decode(encoded.encode("utf-8")).decode("utf-8")
        email, pwd = raw.split("::", 1)
        return email, pwd
    except Exception:
        return None


def _save_session(refresh_token: str) -> bool:
    """refresh token 을 LocalStorage 와 쿠키에 저장하고, 예전 비밀번호 값은 지운다."""
    if not _once("save"):
        return False
    try:
        get_cookie_manager().set(_COOKIE_KEY_REFRESH, refresh_token, max_age=_MAX_AGE, key="ck_set_rt")
    except Exception as e:
        print(f"Cookie save error: {e}")
    ls_done = False
    try:
        res = local_storage("set", storage_key=_LS_KEY_RT, value=refresh_token, component_key="ls_set_rt")
        ls_done = res == "set_done"
        local_storage("remove", storage_key=_OLD_CRED_KEY, component_key="ls_rem_old_cred")
    except Exception as e:
        print(f"LocalStorage save error: {e}")
    return ls_done


def _load_session():
    """저장된 자동 로그인 정보 읽기.
    반환: {"rt": 토큰} / {"old": 예전 값} / "EMPTY"(저장 없음) / None(브라우저 응답 대기)"""
    try:
        ls_data = local_storage("get_all", component_key="ls_get_all")
        if ls_data is None:
            return None
        if isinstance(ls_data, dict):
            if ls_data.get("refresh_token"):
                return {"rt": ls_data["refresh_token"]}
            if ls_data.get("auto_login"):
                return {"old": ls_data["auto_login"]}
        cm = get_cookie_manager()
        if cm.get(_COOKIE_KEY_REFRESH):
            return {"rt": cm.get(_COOKIE_KEY_REFRESH)}
        if cm.get(_OLD_CRED_KEY):
            return {"old": cm.get(_OLD_CRED_KEY)}
        return "EMPTY"
    except Exception as e:
        print(f"Session load error: {e}")
    return None


def _clear_session_file() -> bool:
    """브라우저에 저장된 자동 로그인 정보(토큰·예전 비밀번호 값) 모두 삭제"""
    if not _once("clear"):
        return False
    try:
        cm = get_cookie_manager()
        for i, k in enumerate((_OLD_CRED_KEY, _COOKIE_KEY_REFRESH, _COOKIE_KEY_EMAIL)):
            cm.delete(k, key=f"ck_del_{i}")
    except Exception as e:
        print(f"Cookie clear error: {e}")
    ls_done = False
    try:
        res = local_storage("remove", storage_key=_LS_KEY_RT, component_key="ls_rem_rt")
        ls_done = res == "remove_done"
        local_storage("remove", storage_key=_OLD_CRED_KEY, component_key="ls_rem_cred")
        local_storage("remove", storage_key=_COOKIE_KEY_EMAIL, component_key="ls_rem_old_2")
    except Exception as e:
        print(f"LocalStorage clear error: {e}")
    return ls_done


def _set_logged_in(session, user) -> None:
    st.session_state["user"] = user
    st.session_state["access_token"] = session.access_token
    st.session_state["_saved_rt"] = None
    st.session_state["_pending_session_save"] = session.refresh_token
    st.session_state.pop("_pending_session_clear", None)


def _refresh_if_needed() -> None:
    """로그인 중 access token 이 곧 끝나면 화면을 그리기 전에 갱신하고, 바뀐 refresh token 을 저장 대기에 둔다."""
    if not st.session_state.get("user"):
        return
    try:
        s = get_supabase_client().auth.get_session()   # 끝나기 직전이면 여기서 갱신
    except Exception as e:
        print(f"Session refresh error: {type(e).__name__}")
        return
    if s and s.refresh_token and s.refresh_token not in (st.session_state.get("_saved_rt"),
                                                          st.session_state.get("_pending_session_save")):
        st.session_state["access_token"] = s.access_token
        st.session_state["_pending_session_save"] = s.refresh_token


# ─── 자동 로그인 복원 ────────────────────────────────────────

def try_restore_session() -> bool:
    """저장된 refresh token 으로 자동 로그인. 성공 시 True."""
    if is_authenticated():
        return True

    saved = _load_session()
    if saved is None:
        # 컴포넌트 응답 대기 중: 화면 깜빡임 방지용 로딩 화면
        with st.container():
            st.markdown("<div style='text-align:center; padding:100px; color:#64748b; font-family:sans-serif;'><h4>🔄 자동 로그인 확인 중...</h4></div>", unsafe_allow_html=True)
        st.stop()
    if not isinstance(saved, dict):
        return False

    tried = st.session_state.setdefault("_bad_creds", set())
    val = saved.get("rt") or saved.get("old")
    if val in tried:            # 이번 접속에서 이미 실패한 값은 다시 쓰지 않음
        return False
    ok = False
    try:
        client = get_supabase_client()
        if "rt" in saved:
            res = client.auth.refresh_session(saved["rt"])
        else:
            cred = _decode_old_cred(saved["old"])
            if not cred:
                raise ValueError("bad old cred")
            res = client.auth.sign_in_with_password({"email": cred[0], "password": cred[1]})
        if res.session and res.user:
            _set_logged_in(res.session, res.user)
            ok = True
    except Exception as e:
        print(f"Auto login failed: {type(e).__name__}")
    if ok:
        is_authenticated()      # 새 토큰을 바로 저장 (실패하면 다음 실행에서 다시)
        return True
    tried.add(val)
    st.session_state["_pending_session_clear"] = True
    _clear_session_file()
    return False


# ─── 로그인 / 로그아웃 ──────────────────────────────────────

def login(email: str, password: str) -> bool:
    """이메일/비밀번호로 로그인. 비밀번호는 저장하지 않고 refresh token 만 저장 대기에 둔다."""
    try:
        response = get_supabase_client().auth.sign_in_with_password({"email": email, "password": password})
        if response.session:
            _set_logged_in(response.session, response.user)
            st.session_state.pop("_bad_creds", None)
            return True
    except Exception as e:
        st.error(f"로그인 실패: {e}")
    return False


def logout():
    """로그아웃: 이 기기의 토큰을 서버에서 무효화 + 브라우저 저장값 삭제"""
    try:
        get_supabase_client().auth.sign_out({"scope": "local"})   # 이 기기만 (폰 자동 로그인은 유지)
    except Exception:
        pass
    for key in ["user", "access_token", "_sb_client", "_saved_rt", "_pending_session_save"]:
        st.session_state.pop(key, None)
    st.session_state["_pending_session_clear"] = True
    _clear_session_file()


def is_authenticated() -> bool:
    """현재 세션 로그인 여부 (미뤄 둔 토큰 갱신·저장·삭제도 처리)"""
    _refresh_if_needed()
    rt = st.session_state.get("_pending_session_save")
    if rt:
        if _save_session(rt):
            st.session_state["_saved_rt"] = rt
            st.session_state.pop("_pending_session_save", None)
    if "_pending_session_clear" in st.session_state:
        if _clear_session_file():
            del st.session_state["_pending_session_clear"]
    return "user" in st.session_state and st.session_state["user"] is not None


def get_current_user():
    """현재 로그인된 유저 정보 반환"""
    return st.session_state.get("user", None)


def get_current_user_email() -> str:
    """현재 로그인된 유저 이메일 반환"""
    user = get_current_user()
    return user.email if user else ""


def get_current_user_name() -> str:
    """현재 로그인된 유저 한국어 이름 반환 (준영/지윤)"""
    email = get_current_user_email()
    return EMAIL_TO_NAME.get(email, email)
