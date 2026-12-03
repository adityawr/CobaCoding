from __future__ import annotations

from time import monotonic, sleep
from uuid import uuid4
from dataclasses import dataclass, field

import os
import httpx
import time

DIRECT_LINE_BASE_URL = (
    "https://directline.botframework.com/v3/directline"
)


class CopilotClientError(Exception):
    """Kesalahan aman saat berkomunikasi dengan Copilot Studio."""


class CopilotRateLimitError(CopilotClientError):
    def __init__(self, retry_after: str | None = None):
        self.retry_after = retry_after
        super().__init__(
            "Copilot sedang mencapai batas penggunaan. Coba lagi setelah jeda, "
            "atau pilih skenario disetujui langsung di CACM."
        )


def _check_rate_limit(response: httpx.Response) -> None:
    if response.status_code == 429:
        raise CopilotRateLimitError(response.headers.get("Retry-After"))


def _authorization(value: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {value}",
        "Content-Type": "application/json",
    }

@dataclass(slots=True)
class CopilotConversationState:
    conversation_id: str
    user_id: str

    # Token disembunyikan dari repr agar tidak mudah
    # tercetak ketika object di-log.
    token: str | None = field(
        default=None,
        repr=False,
    )

    watermark: str | None = None
    token_expires_at: float | None = None


@dataclass(slots=True)
class CopilotTurnResult:
    text: str
    state: CopilotConversationState

def _start_copilot_conversation(
    client: httpx.Client,
    secret: str,
) -> CopilotConversationState:
    response = client.post(
        f"{DIRECT_LINE_BASE_URL}/conversations",
        headers=_authorization(secret),
    )

    if response.status_code not in (200, 201):
        raise CopilotClientError(
            "Gagal membuka percakapan dengan Copilot Studio. "
            f"HTTP {response.status_code}."
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise CopilotClientError(
            "Respons pembukaan percakapan bukan JSON yang valid."
        ) from exc

    conversation_id = payload.get("conversationId")

    if not isinstance(conversation_id, str) or not conversation_id:
        raise CopilotClientError(
            "Copilot Studio tidak mengembalikan conversationId."
        )

    token = payload.get("token")
    if not isinstance(token, str) or not token:
        token = None

    expires_in = payload.get("expires_in")
    token_expires_at: float | None = None

    if token:
        try:
            expires_seconds = int(expires_in or 1800)
        except (TypeError, ValueError):
            expires_seconds = 1800

        token_expires_at = time.time() + expires_seconds

    return CopilotConversationState(
        conversation_id=conversation_id,
        user_id=f"dl_{uuid4().hex}",
        token=token,
        watermark=None,
        token_expires_at=token_expires_at,
    )

def _conversation_credential(
    state: CopilotConversationState,
    secret: str,
) -> str:
    if state.token:
        return state.token

    return secret

def _refresh_conversation_token_if_needed(
    client: httpx.Client,
    state: CopilotConversationState,
) -> None:
    if not state.token:
        return

    if state.token_expires_at is None:
        return

    # Refresh jika sisa masa berlaku kurang dari dua menit.
    if state.token_expires_at - time.time() > 120:
        return

    response = client.post(
        f"{DIRECT_LINE_BASE_URL}/tokens/refresh",
        headers=_authorization(state.token),
    )

    if response.status_code not in (200, 201):
        raise CopilotClientError(
            "Gagal memperbarui token percakapan Copilot. "
            f"HTTP {response.status_code}."
        )

    try:
        payload = response.json()
    except ValueError as exc:
        raise CopilotClientError(
            "Respons refresh token bukan JSON yang valid."
        ) from exc

    refreshed_token = payload.get("token")

    if (
        not isinstance(refreshed_token, str)
        or not refreshed_token
    ):
        raise CopilotClientError(
            "Respons refresh tidak memiliki token baru."
        )

    try:
        expires_seconds = int(
            payload.get("expires_in") or 1800
        )
    except (TypeError, ValueError):
        expires_seconds = 1800

    state.token = refreshed_token
    state.token_expires_at = (
        time.time() + expires_seconds
    )

def _post_user_message(
    client: httpx.Client,
    state: CopilotConversationState,
    secret: str,
    prompt: str,
) -> None:
    credential = _conversation_credential(
        state,
        secret,
    )

    response = client.post(
        (
            f"{DIRECT_LINE_BASE_URL}/conversations/"
            f"{state.conversation_id}/activities"
        ),
        headers={
            **_authorization(credential),
            "Content-Type": "application/json",
        },
        json={
            "type": "message",
            "from": {
                "id": state.user_id,
                "name": "CACM User",
            },
            "text": prompt,
            "locale": "id-ID",
        },
    )

    if response.status_code not in (200, 201, 202):
        raise CopilotClientError(
            "Gagal mengirim pesan ke Copilot Studio. "
            f"HTTP {response.status_code}."
        )

def _poll_agent_response(
    client: httpx.Client,
    state: CopilotConversationState,
    secret: str,
    timeout_seconds: float,
) -> str:
    credential = _conversation_credential(
        state,
        secret,
    )

    deadline = time.monotonic() + timeout_seconds
    poll_interval = float(
        os.getenv(
            "COPILOT_POLL_INTERVAL_SECONDS",
            "0.75",
        )
    )
    quiet_seconds = float(
        os.getenv(
            "COPILOT_QUIET_SECONDS",
            "2.0",
        )
    )

    collected_texts: list[str] = []
    seen_activity_ids: set[str] = set()
    last_bot_message_at: float | None = None

    while time.monotonic() < deadline:
        params: dict[str, str] = {}

        if state.watermark:
            params["watermark"] = state.watermark

        response = client.get(
            (
                f"{DIRECT_LINE_BASE_URL}/conversations/"
                f"{state.conversation_id}/activities"
            ),
            headers=_authorization(credential),
            params=params,
        )

        if response.status_code != 200:
            raise CopilotClientError(
                "Gagal mengambil balasan Copilot Studio. "
                f"HTTP {response.status_code}."
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise CopilotClientError(
                "Respons aktivitas Copilot bukan JSON valid."
            ) from exc

        response_watermark = payload.get("watermark")
        if response_watermark is not None:
            state.watermark = str(response_watermark)

        activities = payload.get("activities", [])
        found_new_bot_message = False

        if not isinstance(activities, list):
            activities = []

        for activity in activities:
            if not isinstance(activity, dict):
                continue

            activity_id = activity.get("id")
            if isinstance(activity_id, str):
                if activity_id in seen_activity_ids:
                    continue
                seen_activity_ids.add(activity_id)

            sender = activity.get("from", {})
            sender_id = (
                sender.get("id")
                if isinstance(sender, dict)
                else None
            )

            # Abaikan pesan yang berasal dari user sendiri.
            if sender_id == state.user_id:
                continue

            text_value = activity.get("text")
            value = activity.get("value")
            error_code = value.get("code") if isinstance(value, dict) else None
            if error_code == "GenAIToolPlannerRateLimitReached" or (
                isinstance(text_value, str)
                and (
                    "genaitoolplannerratelimitreached" in text_value.casefold()
                    or text_value.casefold().startswith("the usage limit for generative orchestration has been reached")
                )
            ):
                raise CopilotRateLimitError()
            if activity.get("type") != "message":
                continue

            if (
                isinstance(text_value, str)
                and text_value.strip()
            ):
                collected_texts.append(
                    text_value.strip()
                )
                found_new_bot_message = True

        now = time.monotonic()

        if found_new_bot_message:
            last_bot_message_at = now

        # Direct Line tidak memiliki penanda resmi bahwa agent
        # sudah mengirim pesan terakhir. Kita anggap selesai jika
        # agent sudah menjawab dan tidak ada pesan baru selama
        # quiet_seconds.
        if (
            collected_texts
            and last_bot_message_at is not None
            and now - last_bot_message_at >= quiet_seconds
        ):
            return "\n\n".join(collected_texts)

        time.sleep(poll_interval)

    if collected_texts:
        return "\n\n".join(collected_texts)

    raise CopilotClientError(
        "Copilot Studio tidak memberikan respons "
        "dalam batas waktu yang ditentukan."
    )

def ask_copilot_turn(
    prompt: str,
    state: CopilotConversationState | None = None,
) -> CopilotTurnResult:
    clean_prompt = prompt.strip()

    if not clean_prompt:
        raise CopilotClientError(
            "Prompt Copilot tidak boleh kosong."
        )

    secret = os.getenv(
        "COPILOT_DIRECT_LINE_SECRET",
        "",
    ).strip()

    if not secret:
        raise CopilotClientError(
            "COPILOT_DIRECT_LINE_SECRET "
            "belum dikonfigurasi."
        )

    timeout_seconds = float(
        os.getenv(
            "COPILOT_TIMEOUT_SECONDS",
            "45",
        )
    )

    timeout = httpx.Timeout(
        connect=10,
        read=20,
        write=10,
        pool=10,
    )

    try:
        with httpx.Client(timeout=timeout, event_hooks={"response": [_check_rate_limit]}) as client:
            active_state = state

            if active_state is None:
                active_state = (
                    _start_copilot_conversation(
                        client,
                        secret,
                    )
                )
            else:
                _refresh_conversation_token_if_needed(
                    client,
                    active_state,
                )

            _post_user_message(
                client,
                active_state,
                secret,
                clean_prompt,
            )

            response_text = _poll_agent_response(
                client,
                active_state,
                secret,
                timeout_seconds,
            )

            return CopilotTurnResult(
                text=response_text,
                state=active_state,
            )

    except CopilotClientError:
        raise
    except httpx.TimeoutException as exc:
        raise CopilotClientError(
            "Koneksi ke Copilot Studio mengalami timeout."
        ) from exc
    except httpx.HTTPError as exc:
        raise CopilotClientError(
            "Terjadi kesalahan komunikasi HTTP "
            "dengan Copilot Studio."
        ) from exc

def ask_copilot(prompt: str) -> str:
    """
    Wrapper kompatibilitas untuk endpoint lama.

    Setiap pemanggilan tetap membuka percakapan baru.
    Endpoint chat V2 nantinya menggunakan
    ask_copilot_turn() agar state dapat dipertahankan.
    """
    result = ask_copilot_turn(
        prompt=prompt,
        state=None,
    )

    return result.text
    secret = os.getenv(
        "COPILOT_DIRECT_LINE_SECRET",
        "",
    ).strip()

    if not secret:
        raise CopilotClientError(
            "COPILOT_DIRECT_LINE_SECRET belum dikonfigurasi."
        )

    timeout_seconds = float(
        os.getenv("COPILOT_TIMEOUT_SECONDS", "45")
    )

    user_id = f"dl_{uuid4().hex}"

    timeout = httpx.Timeout(
        connect=10,
        read=20,
        write=10,
        pool=10,
    )

    try:
        with httpx.Client(timeout=timeout) as client:
            # Secret hanya digunakan dari backend untuk membuka
            # percakapan. Secret tidak dikirim ke browser.
            start_response = client.post(
                f"{DIRECT_LINE_BASE_URL}/conversations",
                headers=_authorization(secret),
            )

            if start_response.status_code not in (200, 201):
                raise CopilotClientError(
                    "Gagal membuka percakapan dengan Copilot Studio. "
                    f"HTTP {start_response.status_code}."
                )

            conversation = start_response.json()

            conversation_id = conversation.get(
                "conversationId"
            )

            token = conversation.get("token")

            if not conversation_id or not token:
                raise CopilotClientError(
                    "Microsoft tidak mengembalikan "
                    "conversationId atau token."
                )

            activity_url = (
                f"{DIRECT_LINE_BASE_URL}/conversations/"
                f"{conversation_id}/activities"
            )

            message = {
                "type": "message",
                "from": {
                    "id": user_id,
                    "name": "CACM User",
                },
                "text": prompt,
                "textFormat": "plain",
                "locale": "id-ID",
            }

            send_response = client.post(
                activity_url,
                headers=_authorization(token),
                json=message,
            )

            if send_response.status_code not in (200, 201, 202):
                raise CopilotClientError(
                    "Prompt gagal dikirim ke Copilot Studio. "
                    f"HTTP {send_response.status_code}."
                )

            deadline = monotonic() + timeout_seconds
            watermark: str | None = None
            received_ids: set[str] = set()
            bot_messages: list[str] = []
            last_message_time: float | None = None

            while monotonic() < deadline:
                params = {}

                if watermark:
                    params["watermark"] = watermark

                activities_response = client.get(
                    activity_url,
                    headers=_authorization(token),
                    params=params,
                )

                if activities_response.status_code != 200:
                    raise CopilotClientError(
                        "Gagal mengambil jawaban agent. "
                        f"HTTP {activities_response.status_code}."
                    )

                payload = activities_response.json()
                watermark = payload.get(
                    "watermark",
                    watermark,
                )

                for activity in payload.get("activities", []):
                    activity_id = activity.get("id")

                    if activity_id and activity_id in received_ids:
                        continue

                    if activity_id:
                        received_ids.add(activity_id)

                    if activity.get("type") != "message":
                        continue

                    sender_id = (
                        activity.get("from", {}).get("id")
                    )

                    text = activity.get("text")

                    if sender_id == user_id or not text:
                        continue

                    bot_messages.append(text.strip())
                    last_message_time = monotonic()

                # Tunggu sebentar untuk memastikan agent sudah
                # selesai mengirim bagian jawabannya.
                if (
                    bot_messages
                    and last_message_time is not None
                    and monotonic() - last_message_time >= 1.5
                ):
                    return bot_messages[-1]

                sleep(0.75)

    except httpx.RequestError as exc:
        raise CopilotClientError(
            "Tidak dapat terhubung ke layanan Microsoft."
        ) from exc

    raise CopilotClientError(
        "Agent tidak memberikan jawaban dalam batas waktu."
    )
