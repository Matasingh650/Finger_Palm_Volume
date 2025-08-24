# # finger_palm_volume.py
# # Control Windows system volume by finger + palm gestures.
# # - Index-only up (pointing) => volume = map(index_tip_y) from top(100%) to bottom(0%)
# # - Open palm (>=4 fingers up) => unmute
# # - Fist (<=1 finger up)       => mute
# # Keys: 'c' calibrate top/bottom, Esc quit

# # ---------------- Silence logs before imports ----------------
# import os
# os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
# os.environ["GLOG_minloglevel"] = "3"
# os.environ["KMP_WARNINGS"] = "0"
# os.environ["OMP_NUM_THREADS"] = "1"
# try:
#     from absl import logging as absl_logging
#     absl_logging.set_verbosity("error")
# except Exception:
#     pass

# # ---------------- Imports ----------------
# import cv2
# import numpy as np
# import mediapipe as mp
# import time
# from ctypes import cast, POINTER
# from comtypes import CLSCTX_ALL
# from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

# # ---------------- System volume (Windows) ----------------
# _devices = AudioUtilities.GetSpeakers()
# _interface = _devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
# _endpoint = cast(_interface, POINTER(IAudioEndpointVolume))

# def set_volume_scalar(x: float):
#     _endpoint.SetMasterVolumeLevelScalar(float(np.clip(x, 0.0, 1.0)), None)

# def get_volume_scalar() -> float:
#     return float(_endpoint.GetMasterVolumeLevelScalar())

# def set_mute(flag: bool):
#     _endpoint.SetMute(1 if flag else 0, None)

# def is_muted() -> bool:
#     try:
#         return bool(_endpoint.GetMute())
#     except Exception:
#         return False

# # ---------------- MediaPipe Hands ----------------
# mp_hands = mp.solutions.hands
# mp_draw = mp.solutions.drawing_utils
# hands = mp_hands.Hands(static_image_mode=False,
#                        max_num_hands=1,
#                        min_detection_confidence=0.6,
#                        min_tracking_confidence=0.6)

# # ---------------- Helpers ----------------
# def fingers_up(landmarks, img_w, img_h):
#     """Return [thumb, index, middle, ring, pinky] flags (1 up, 0 down)."""
#     tip_ids = [4, 8, 12, 16, 20]
#     pip_ids = [2, 6, 10, 14, 18]
#     pts = [(int(l.x * img_w), int(l.y * img_h)) for l in landmarks]

#     fingers = [0, 0, 0, 0, 0]
#     wrist_x = pts[0][0]; index_mcp_x = pts[5][0]
#     right_hand = index_mcp_x > wrist_x
#     # Thumb: compare x (sideways)
#     fingers[0] = 1 if ((pts[4][0] < pts[2][0]) if right_hand else (pts[4][0] > pts[2][0])) else 0
#     # Others: tip y < pip y => up
#     for i, (tip, pip) in enumerate(zip(tip_ids[1:], pip_ids[1:]), start=1):
#         fingers[i] = 1 if pts[tip][1] < pts[pip][1] else 0
#     return fingers, pts

# def draw_volume_bar(img, vol_pct, muted):
#     h, w = img.shape[:2]
#     x1, y1, x2, y2 = 50, 100, 80, h - 100
#     cv2.rectangle(img, (x1, y1), (x2, y2), (80, 80, 80), 2)
#     vol_pct = int(np.clip(vol_pct, 0, 100))
#     fill_h = int((y2 - y1) * vol_pct / 100.0)
#     cv2.rectangle(img, (x1+3, y2 - fill_h), (x2-3, y2), (255, 255, 255), -1)
#     label = "MUTED" if muted else f"{vol_pct}%"
#     color = (0, 0, 255) if muted else (255, 255, 255)
#     cv2.putText(img, label, (40, y1 - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.8, color, 2, cv2.LINE_AA)

# def draw_info(img, mode_text):
#     y = 28
#     for ln in ["Finger+Palm Volume:",
#                "Index-only up -> finger height = volume",
#                "Fist=mute | Open palm=unmute",
#                "Press 'c' to calibrate top/bottom | Esc to quit",
#                f"Mode: {mode_text}"]:
#         cv2.putText(img, ln, (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 220, 220), 2, cv2.LINE_AA)
#         y += 24

# # ---------------- Calibration & smoothing ----------------
# # We map index fingertip Y to volume; by default top=15% of frame, bottom=85%.
# TOP_ZONE = 0.15   # relative (0..1) of frame height = 100% volume
# BOT_ZONE = 0.85   # relative (0..1) = 0% volume
# alpha = 0.15      # smoothing: lower = smoother
# smoothed = get_volume_scalar()
# last_mute_toggle = 0.0
# DEBOUNCE = 0.5

# # ---------------- Camera ----------------
# cap = cv2.VideoCapture(0)
# cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
# cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

# print("Starting... Point with INDEX finger to set volume; Fist=mute, Open palm=unmute. 'c' calibrates, Esc quits.")

# while True:
#     ok, frame = cap.read()
#     if not ok:
#         break
#     frame = cv2.flip(frame, 1)
#     h, w = frame.shape[:2]

#     rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
#     results = hands.process(rgb)

#     cur_scalar = get_volume_scalar()
#     muted = is_muted()
#     mode = "—"

#     if results.multi_hand_landmarks:
#         hand = results.multi_hand_landmarks[0]
#         lm = hand.landmark
#         mp_draw.draw_landmarks(
#             frame, hand, mp_hands.HAND_CONNECTIONS,
#             mp_draw.DrawingSpec(color=(120, 255, 120), thickness=2, circle_radius=2),
#             mp_draw.DrawingSpec(color=(120, 120, 255), thickness=2),
#         )
#         fup, pts = fingers_up(lm, w, h)
#         total_up = sum(fup)

#         # Fingertip of index
#         idx_tip = pts[8]  # (x, y)
#         cv2.circle(frame, idx_tip, 7, (0, 255, 0), -1)

#         # Palm logic
#         if total_up <= 1:  # fist -> mute
#             if time.time() - last_mute_toggle > DEBOUNCE and not muted:
#                 set_mute(True); muted = True; last_mute_toggle = time.time()
#             mode = "Fist → Mute"
#         elif total_up >= 4:  # open palm -> unmute
#             if time.time() - last_mute_toggle > DEBOUNCE and muted:
#                 set_mute(False); muted = False; last_mute_toggle = time.time()
#             mode = "Open Palm → Unmute"
#         else:
#             # If ONLY index up (thumb down, middle/ring/pinky down), treat as pointing mode
#             only_index_up = (fup[1] == 1) and (fup[0] + fup[2] + fup[3] + fup[4] == 0)
#             if only_index_up and not muted:
#                 # Map index y to volume. Top of frame (TOP_ZONE*h) = 100%, bottom (BOT_ZONE*h) = 0%.
#                 top_px = int(TOP_ZONE * h)
#                 bot_px = int(BOT_ZONE * h)
#                 y = np.clip(idx_tip[1], top_px, bot_px)
#                 target = 1.0 - (y - top_px) / max(1, (bot_px - top_px))  # 1 at top, 0 at bottom
#                 smoothed = alpha * target + (1 - alpha) * smoothed
#                 set_volume_scalar(smoothed)
#                 cur_scalar = smoothed
#                 mode = "Index-only → Finger height = Volume"
#             else:
#                 mode = "Hold fist/open palm or point with index"

#         # Draw guides for top/bottom zones
#         top_px = int(TOP_ZONE * h)
#         bot_px = int(BOT_ZONE * h)
#         cv2.line(frame, (0, top_px), (w, top_px), (200, 200, 200), 1)
#         cv2.line(frame, (0, bot_px), (w, bot_px), (200, 200, 200), 1)
#         cv2.putText(frame, "100%", (w - 60, top_px - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)
#         cv2.putText(frame, "0%",   (w - 60, bot_px + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)

#     # UI
#     draw_volume_bar(frame, int(get_volume_scalar() * 100), is_muted())
#     draw_info(frame, mode)

#     cv2.imshow("Finger + Palm Volume", frame)
#     key = cv2.waitKey(1) & 0xFF

#     if key == ord('c'):
#         # Calibrate: press near top desired point, then press again near bottom
#         # First press sets TOP_ZONE to current index tip y; second press sets BOT_ZONE.
#         if results.multi_hand_landmarks:
#             lm = results.multi_hand_landmarks[0].landmark
#             idx_y = int(lm[8].y * h)  # index tip y in px
#             # decide which bound to set based on distance to current bounds
#             # closer to top -> set top, else set bottom
#             if abs(idx_y - int(TOP_ZONE * h)) <= abs(idx_y - int(BOT_ZONE * h)):
#                 TOP_ZONE = max(0.02, min((idx_y / h), 0.45))
#                 print(f"Calibrated TOP_ZONE -> {TOP_ZONE:.2f} (y={idx_y})")
#             else:
#                 BOT_ZONE = max(0.55, min((idx_y / h), 0.98))
#                 print(f"Calibrated BOT_ZONE -> {BOT_ZONE:.2f} (y={idx_y})")
#     elif key == 27:  # Esc
#         break

# cap.release()
# cv2.destroyAllWindows()


# finger_palm_volume.py
# Control Windows system volume by finger + palm gestures.
# - Index-only up (pointing): vertical index fingertip position -> 0..100% volume
# - Fist (<=1 finger up): step DOWN by 10%
# - Open palm (>=4 fingers up): step UP by 10%
# - 'c' calibrates top/bottom zones; Esc quits

# ---------------- Silence logs before imports ----------------
import os
os.environ["TF_CPP_MIN_LOG_LEVEL"] = "3"
os.environ["GLOG_minloglevel"] = "3"
os.environ["KMP_WARNINGS"] = "0"
os.environ["OMP_NUM_THREADS"] = "1"
try:
    from absl import logging as absl_logging
    absl_logging.set_verbosity("error")
except Exception:
    pass

# ---------------- Imports ----------------
import cv2
import numpy as np
import mediapipe as mp
import time
import math
from ctypes import cast, POINTER
from comtypes import CLSCTX_ALL
from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume

# ---------------- System volume (Windows) ----------------
_devices = AudioUtilities.GetSpeakers()
_interface = _devices.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
_endpoint = cast(_interface, POINTER(IAudioEndpointVolume))

def set_volume_scalar(x: float):
    _endpoint.SetMasterVolumeLevelScalar(float(np.clip(x, 0.0, 1.0)), None)

def get_volume_scalar() -> float:
    return float(_endpoint.GetMasterVolumeLevelScalar())

def set_mute(flag: bool):
    _endpoint.SetMute(1 if flag else 0, None)

def is_muted() -> bool:
    try:
        return bool(_endpoint.GetMute())
    except Exception:
        return False

# ---------------- MediaPipe Hands ----------------
mp_hands = mp.solutions.hands
mp_draw = mp.solutions.drawing_utils
hands = mp_hands.Hands(static_image_mode=False,
                       max_num_hands=1,
                       min_detection_confidence=0.6,
                       min_tracking_confidence=0.6)

# ---------------- Helpers ----------------
def fingers_up(landmarks, img_w, img_h):
    """Return [thumb, index, middle, ring, pinky] flags (1 up, 0 down), and pixel points."""
    tip_ids = [4, 8, 12, 16, 20]
    pip_ids = [2, 6, 10, 14, 18]
    pts = [(int(l.x * img_w), int(l.y * img_h)) for l in landmarks]

    fingers = [0, 0, 0, 0, 0]
    wrist_x = pts[0][0]; index_mcp_x = pts[5][0]
    right_hand = index_mcp_x > wrist_x
    # Thumb: compare x (sideways)
    fingers[0] = 1 if ((pts[4][0] < pts[2][0]) if right_hand else (pts[4][0] > pts[2][0])) else 0
    # Others: tip y < pip y => up
    for i, (tip, pip) in enumerate(zip(tip_ids[1:], pip_ids[1:]), start=1):
        fingers[i] = 1 if pts[tip][1] < pts[pip][1] else 0
    return fingers, pts

def draw_volume_bar(img, vol_pct, status_text=None):
    h, w = img.shape[:2]
    x1, y1, x2, y2 = 50, 100, 80, h - 100
    cv2.rectangle(img, (x1, y1), (x2, y2), (80, 80, 80), 2)
    vol_pct = int(np.clip(vol_pct, 0, 100))
    fill_h = int((y2 - y1) * vol_pct / 100.0)
    cv2.rectangle(img, (x1+3, y2 - fill_h), (x2-3, y2), (255, 255, 255), -1)
    label = f"{vol_pct}%"
    cv2.putText(img, label, (40, y1 - 20), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 2, cv2.LINE_AA)
    if status_text:
        cv2.putText(img, status_text, (20, y1 - 50), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (180, 255, 180), 2, cv2.LINE_AA)

def draw_info(img, top_px, bot_px):
    h, w = img.shape[:2]
    # guides
    cv2.line(img, (0, top_px), (w, top_px), (200, 200, 200), 1)
    cv2.line(img, (0, bot_px), (w, bot_px), (200, 200, 200), 1)
    cv2.putText(img, "100%", (w - 60, top_px - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)
    cv2.putText(img, "0%",   (w - 60, bot_px + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (230, 230, 230), 1, cv2.LINE_AA)

    y = 28
    for ln in ["Finger+Palm Volume:",
               "Index-only up -> finger height = volume",
               "Fist: step down 10% | Open palm: step up 10%",
               "Press 'c' to calibrate top/bottom | Esc to quit"]:
        cv2.putText(img, ln, (20, y), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (220, 220, 220), 2, cv2.LINE_AA)
        y += 24

# ---------------- Calibration & smoothing ----------------
TOP_ZONE = 0.15   # relative (0..1) of frame height = 100% volume
BOT_ZONE = 0.85   # relative (0..1) = 0% volume
alpha = 0.15      # smoothing for index-follow mode
smoothed = get_volume_scalar()

# Step control settings
STEP = 0.10              # 10% per step
STEP_DEBOUNCE = 0.35     # seconds between steps to avoid rapid repeats
last_step_time = 0.0

# ---------------- Camera ----------------
cap = cv2.VideoCapture(0)
cap.set(cv2.CAP_PROP_FRAME_WIDTH,  640)
cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)

print("Starting... Index-only = volume by height. Fist: -10%, Open palm: +10%. 'c' calibrates, Esc quits.")

while True:
    ok, frame = cap.read()
    if not ok:
        break
    frame = cv2.flip(frame, 1)
    h, w = frame.shape[:2]

    rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
    results = hands.process(rgb)

    status_text = None

    if results.multi_hand_landmarks:
        hand = results.multi_hand_landmarks[0]
        lm = hand.landmark
        mp_draw.draw_landmarks(
            frame, hand, mp_hands.HAND_CONNECTIONS,
            mp_draw.DrawingSpec(color=(120, 255, 120), thickness=2, circle_radius=2),
            mp_draw.DrawingSpec(color=(120, 120, 255), thickness=2),
        )
        fup, pts = fingers_up(lm, w, h)
        total_up = sum(fup)
        idx_tip = pts[8]
        cv2.circle(frame, idx_tip, 7, (0, 255, 0), -1)

        now = time.time()

        # Fist -> step down 10%
        if total_up <= 1:
            if now - last_step_time > STEP_DEBOUNCE:
                new_scalar = max(0.0, get_volume_scalar() - STEP)
                set_volume_scalar(new_scalar)
                last_step_time = now
                status_text = f"Step Down → {int(new_scalar*100)}%"

        # Open palm -> step up 10%
        elif total_up >= 4:
            if now - last_step_time > STEP_DEBOUNCE:
                new_scalar = min(1.0, get_volume_scalar() + STEP)
                set_volume_scalar(new_scalar)
                last_step_time = now
                status_text = f"Step Up → {int(new_scalar*100)}%"

        else:
            # Index-only up -> continuous control
            only_index_up = (fup[1] == 1) and (fup[0] + fup[2] + fup[3] + fup[4] == 0)
            if only_index_up:
                top_px = int(TOP_ZONE * h)
                bot_px = int(BOT_ZONE * h)
                y = np.clip(idx_tip[1], top_px, bot_px)
                target = 1.0 - (y - top_px) / max(1, (bot_px - top_px))
                smoothed = alpha * target + (1 - alpha) * smoothed
                set_volume_scalar(smoothed)
                status_text = f"Index Control → {int(smoothed*100)}%"

    # Draw guides & bar
    draw_info(frame, top_px=int(TOP_ZONE * h), bot_px=int(BOT_ZONE * h))
    draw_volume_bar(frame, int(get_volume_scalar() * 100), status_text=status_text)

    cv2.imshow("Finger + Palm Volume (Step mode)", frame)
    key = cv2.waitKey(1) & 0xFF

    if key == ord('c') and results.multi_hand_landmarks:
        lm = results.multi_hand_landmarks[0].landmark
        idx_y = int(lm[8].y * h)
        if abs(idx_y - int(TOP_ZONE * h)) <= abs(idx_y - int(BOT_ZONE * h)):
            TOP_ZONE = max(0.02, min((idx_y / h), 0.45))
            print(f"Calibrated TOP_ZONE -> {TOP_ZONE:.2f} (y={idx_y})")
        else:
            BOT_ZONE = max(0.55, min((idx_y / h), 0.98))
            print(f"Calibrated BOT_ZONE -> {BOT_ZONE:.2f} (y={idx_y})")

    elif key == 27:  # Esc
        break

cap.release()
cv2.destroyAllWindows()
