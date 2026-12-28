import math

# Mock hand landmarks and scale ratio for testing
# Thumb tip (4), Index tip (8), Middle tip (12), Ring tip (16), Pinky tip (20)
# Mocking a clear PINCH gesture
landmarks = {
    4:  {'x': 0.1, 'y': 0.1}, # Thumb tip
    8:  {'x': 0.12, 'y': 0.12}, # Index tip (close)
    12: {'x': 0.4, 'y': 0.4}, # Middle tip (extended)
    16: {'x': 0.5, 'y': 0.5}, # Ring tip (extended)
    20: {'x': 0.6, 'y': 0.6}, # Pinky tip (extended)
    'wrist': {'x': 0.0, 'y': 0.0}
}
hand_scale = 1.0 # Standardized scale for this test

# Threshold constants from the plan
PINCH_ENTER_THRESHOLD = 0.1

def dist(p1, p2):
    return math.sqrt((p1['x'] - p2['x'])**2 + (p1['y'] - p2['y'])**2)

# 1. Pinch Detection Logic
d48 = dist(landmarks[4], landmarks[8])
normalized_d48 = d48 / hand_scale
is_pinch_candidate = normalized_d48 < PINCH_ENTER_THRESHOLD

# Pinch confirmation requires other fingers to NOT be all curled
# For simplicity, checking if at least one is extended far from wrist
other_fingers = [12, 16, 20]
not_all_curled = any(dist(landmarks[f], landmarks['wrist']) > 0.3 for f in other_fingers)

is_pinch = is_pinch_candidate and not_all_curled

print(f"Pinch status: {is_pinch}, normalized dist: {normalized_d48}")