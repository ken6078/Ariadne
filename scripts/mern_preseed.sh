#!/usr/bin/env bash
# =============================================================================
# MERN Forum Content Pre-Seeder
# =============================================================================
# Creates boards, threads, answers, messages, folders, and files via the MERN
# Forum API so the agent has content to interact with (view, edit, reply, delete).
#
# Usage:  bash scripts/mern_preseed.sh [API_BASE_URL]
#   API_BASE_URL  defaults to http://localhost:8000
#
# Prerequisites:
#   - MERN Forum container running (docker-mern_forum_app_3004)
#   - Users "admin" (role 3) and "testadmin1" (role 1) exist
# =============================================================================
set -euo pipefail

API="${1:-http://localhost:8000}"
echo "[MERN-PreSeed] API base: $API"

# ── Helpers ──────────────────────────────────────────────────────────────────
json_field() {
  local field="$1"
  python3 - "$field" <<'PY'
import json
import sys

field = sys.argv[1]
raw = sys.stdin.read().strip()
if not raw:
    print("")
    raise SystemExit(0)
try:
    data = json.loads(raw)
except Exception:
    print("")
    raise SystemExit(0)

value = data.get(field, "") if isinstance(data, dict) else ""
print("" if value is None else value)
PY
}

post_json() {
  local path="$1"
  local body="$2"
  curl -sS -X POST "$API$path" \
    -H 'Content-Type: application/json' \
    -d "$body" 2>/dev/null || true
}

login() {
  local user="$1" pass="$2"
  post_json "/auth/login" "{\"username\":\"$user\",\"password\":\"$pass\"}" | json_field accessToken
}

login_retry() {
  local user="$1" pass="$2" attempts="${3:-20}" delay="${4:-3}"
  local token=""
  for _ in $(seq 1 "$attempts"); do
    token=$(login "$user" "$pass")
    if [ -n "$token" ]; then
      printf '%s\n' "$token"
      return 0
    fi
    sleep "$delay"
  done
  return 1
}

ensure_user() {
  local username="$1" email="$2" password="$3"
  local token=""
  token=$(login_retry "$username" "$password" 3 1 || true)
  if [ -n "$token" ]; then
    printf '%s\n' "$token"
    return 0
  fi

  echo "[MERN-PreSeed] Creating user $username via fallback registration..."
  post_json "/api/users/register" "{\"name\":\"$username\",\"email\":\"$email\",\"password\":\"$password\",\"password2\":\"$password\"}" > /dev/null
  post_json "/auth/register" "{\"username\":\"$username\",\"email\":\"$email\",\"password\":\"$password\",\"password2\":\"$password\"}" > /dev/null
  post_json "/auth/register" "{\"username\":\"$username\",\"email\":\"$email\",\"password\":\"$password\"}" > /dev/null

  token=$(login_retry "$username" "$password" 15 2 || true)
  printf '%s\n' "$token"
}

# ── Login as admin (role 3) and regular user (role 1) ────────────────────────
echo "[MERN-PreSeed] Waiting for auth endpoint..."
ADMIN_TOKEN=$(login_retry admin selab1623 30 2 || true)
if [ -z "$ADMIN_TOKEN" ]; then
  echo "[MERN-PreSeed] Admin login failed, trying to seed admin account..."
  post_json "/api/users/register" '{"name":"admin","email":"admin@test.com","password":"selab1623","password2":"selab1623"}' > /dev/null
  post_json "/auth/register" '{"username":"admin","email":"admin@test.com","password":"selab1623","password2":"selab1623"}' > /dev/null
  ADMIN_TOKEN=$(login_retry admin selab1623 20 2 || true)
fi

echo "[MERN-PreSeed] Logging in as admin..."
if [ -z "$ADMIN_TOKEN" ]; then
  echo "[MERN-PreSeed] ERROR: Failed to login as admin"
  exit 1
fi
echo "[MERN-PreSeed] Admin token obtained (${#ADMIN_TOKEN} chars)"

echo "[MERN-PreSeed] Logging in as testadmin1..."
USER_TOKEN=$(ensure_user testadmin1 testadmin1@test.com selab1623)
if [ -z "$USER_TOKEN" ]; then
  echo "[MERN-PreSeed] ERROR: Failed to login/create testadmin1"
  exit 1
fi
echo "[MERN-PreSeed] User token obtained (${#USER_TOKEN} chars)"

# ── Create Boards (admin only, role 3) ───────────────────────────────────────
echo "[MERN-PreSeed] Creating boards..."
BOARD_IDS=()
for i in 1 2 3; do
  NAMES=("general" "tech" "offtopic")
  TITLES=("General Discussion" "Technology" "Off Topic")
  DESCS=("General discussion board" "Technology and programming" "Casual conversations")
  RESP=$(curl -sf -X POST "$API/api/board/create" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"name\":\"${NAMES[$i-1]}\",\"title\":\"${TITLES[$i-1]}\",\"body\":\"${DESCS[$i-1]}\",\"position\":$i}" 2>/dev/null || echo '{}')
  BID=$(echo "$RESP" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('_id',d.get('board',{}).get('_id','')))" 2>/dev/null || echo "")
  if [ -n "$BID" ]; then
    BOARD_IDS+=("$BID")
    echo "  Board $i: ${TITLES[$i-1]} ($BID)"
  else
    echo "  Board $i: creation returned: ${RESP:0:100}"
  fi
done

# If no boards created, try to get existing
if [ ${#BOARD_IDS[@]} -eq 0 ]; then
  echo "[MERN-PreSeed] No new boards created, checking existing..."
  BOARD_IDS=($(curl -sf "$API/api/boards" | python3 -c "import json,sys; [print(b['_id']) for b in json.load(sys.stdin).get('docs',[])]" 2>/dev/null))
  echo "  Found ${#BOARD_IDS[@]} existing boards"
fi

# ── Create Threads (regular user) ───────────────────────────────────────────
echo "[MERN-PreSeed] Creating threads..."
THREAD_IDS=()
for BID in "${BOARD_IDS[@]:0:3}"; do
  for j in 1 2; do
    TITLES=("Welcome Thread" "Test Discussion" "How to use this forum" "Feature Request" "Bug Report" "Random Chat")
    BODIES=("Welcome to this discussion board! Feel free to post." "This is a test thread for discussion." "Here are some tips for using this forum effectively." "I would like to request a new feature." "I found a bug in the application." "Just chatting about random topics.")
    IDX=$(( (j-1) % 6 ))
    # Thread creation uses multipart/form-data with postData JSON field
    RESP=$(curl -sf -X POST "$API/api/thread/create" \
      -H "Authorization: Bearer $USER_TOKEN" \
      -F "postData={\"boardId\":\"$BID\",\"title\":\"${TITLES[$IDX]} #$j\",\"body\":\"${BODIES[$IDX]}\"}" 2>/dev/null || echo '{}')
    TID=$(echo "$RESP" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('_id',d.get('thread',{}).get('_id','')))" 2>/dev/null || echo "")
    if [ -n "$TID" ]; then
      THREAD_IDS+=("$TID")
      echo "  Thread: ${TITLES[$IDX]} #$j ($TID)"
    else
      echo "  Thread creation returned: ${RESP:0:80}"
    fi
  done
done

# ── Create Answers/Replies (regular user) ────────────────────────────────────
echo "[MERN-PreSeed] Creating answers..."
for TID in "${THREAD_IDS[@]:0:4}"; do
  for k in 1 2; do
    BODIES=("Great post! I agree with your points." "Thanks for sharing this information." "I have a different perspective on this." "Could you elaborate on that?")
    IDX=$(( (k-1) % 4 ))
    RESP=$(curl -sf -X POST "$API/api/answer/create" \
      -H "Authorization: Bearer $USER_TOKEN" \
      -F "postData={\"threadId\":\"$TID\",\"body\":\"${BODIES[$IDX]}\"}" 2>/dev/null || echo '{}')
    AID=$(echo "$RESP" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('_id',d.get('answer',{}).get('_id','')))" 2>/dev/null || echo "")
    if [ -n "$AID" ]; then
      echo "  Answer on $TID: ($AID)"
    fi
  done
done

# ── Create Folders (admin only, needs name+title+body+position) ──────────────
echo "[MERN-PreSeed] Creating folders..."
FOLDER_COUNT=0
for i in 1 2 3; do
  FNAMES=("documents" "images" "downloads")
  FTITLES=("Documents" "Images" "Downloads")
  FBODIES=("Document storage folder" "Image gallery folder" "Downloaded files folder")
  RESP=$(curl -sf -X POST "$API/api/folder/create" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"name\":\"${FNAMES[$i-1]}\",\"title\":\"${FTITLES[$i-1]}\",\"body\":\"${FBODIES[$i-1]}\",\"position\":$i}" 2>/dev/null || echo '{}')
  FID=$(echo "$RESP" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('_id',d.get('folder',{}).get('_id','')))" 2>/dev/null || echo "")
  if [ -n "$FID" ]; then
    FOLDER_COUNT=$((FOLDER_COUNT+1))
    echo "  Folder: ${FTITLES[$i-1]} ($FID)"
  fi
done

# ── Create Messages (between admin and testadmin1) ──────────────────────────
echo "[MERN-PreSeed] Creating messages..."
# Get admin user ID
ADMIN_ID=$(curl -sf -X POST "$API/auth/login" \
  -H 'Content-Type: application/json' \
  -d '{"username":"admin","password":"selab1623"}' | python3 -c "import json,sys; print(json.load(sys.stdin).get('user',{}).get('id',''))" 2>/dev/null || echo "")

USER_ID=$(curl -sf -X POST "$API/auth/login" \
  -H 'Content-Type: application/json' \
  -d '{"username":"testadmin1","password":"selab1623"}' | python3 -c "import json,sys; print(json.load(sys.stdin).get('user',{}).get('id',''))" 2>/dev/null || echo "")

if [ -n "$ADMIN_ID" ] && [ -n "$USER_ID" ]; then
  # Admin sends message to testadmin1 (uses multipart/form-data with postData JSON field)
  for msg in "Hello, welcome to the forum!" "Please check the new boards" "Let me know if you have questions"; do
    curl -sf -X POST "$API/api/message/create" \
      -H "Authorization: Bearer $ADMIN_TOKEN" \
      -F "postData={\"to\":\"$USER_ID\",\"body\":\"$msg\"}" > /dev/null 2>&1 || true
    echo "  Message (admin→user): $msg"
  done
  # testadmin1 replies
  for msg in "Thanks for the welcome!" "I will check them out"; do
    curl -sf -X POST "$API/api/message/create" \
      -H "Authorization: Bearer $USER_TOKEN" \
      -F "postData={\"to\":\"$ADMIN_ID\",\"body\":\"$msg\"}" > /dev/null 2>&1 || true
    echo "  Message (user→admin): $msg"
  done
fi

# ── Create a Report (regular user, needs threadId + postId) ─────────────────
echo "[MERN-PreSeed] Creating reports..."
if [ ${#THREAD_IDS[@]} -gt 0 ]; then
  RESP=$(curl -sf -X POST "$API/api/report/create" \
    -H "Authorization: Bearer $USER_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"threadId\":\"${THREAD_IDS[0]}\",\"postId\":\"${THREAD_IDS[0]}\",\"body\":\"This thread may violate community guidelines\"}" 2>/dev/null || echo '{}')
  echo "  Report created: ${RESP:0:80}"
fi

# ══════════════════════════════════════════════════════════════════════════════
# Phase 2: Exercise API endpoints for deeper coverage
# ══════════════════════════════════════════════════════════════════════════════
echo ""
echo "[MERN-PreSeed] Phase 2: Exercising API routes for coverage..."
echo "[MERN-PreSeed] Waiting for rate-limit window reset (20s)..."
sleep 5

# ── GET endpoints (no side effects) ──────────────────────────────────────────
echo "[MERN-PreSeed] Hitting GET endpoints..."
# GeneralController
curl -sf "$API/api/search?query=test" > /dev/null 2>&1 && echo "  GET /api/search ✓" || true
curl -sf "$API/api/stats" > /dev/null 2>&1 && echo "  GET /api/stats ✓" || true
curl -sf "$API/api/users" > /dev/null 2>&1 && echo "  GET /api/users ✓" || true
curl -sf "$API/api/admins" > /dev/null 2>&1 && echo "  GET /api/admins ✓" || true
curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user?userName=admin" > /dev/null 2>&1 && echo "  GET /api/user ✓" || true
if [ -n "$ADMIN_ID" ]; then
  curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/stats?userId=$ADMIN_ID" > /dev/null 2>&1 && echo "  GET /api/user/stats ✓" || true
  curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/threads?userId=$ADMIN_ID" > /dev/null 2>&1 && echo "  GET /api/user/threads ✓" || true
  curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/answers?userId=$ADMIN_ID" > /dev/null 2>&1 && echo "  GET /api/user/answers ✓" || true
  curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/bans?userId=$ADMIN_ID" > /dev/null 2>&1 && echo "  GET /api/user/bans ✓" || true
  curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/authHistory?userId=$ADMIN_ID" > /dev/null 2>&1 && echo "  GET /api/user/authHistory ✓" || true
  curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/authHistory/search?ip=127.0.0.1" > /dev/null 2>&1 && echo "  GET /api/user/authHistory/search ✓" || true
fi
curl -sf "$API/api/bans" > /dev/null 2>&1 && echo "  GET /api/bans ✓" || true
curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/reports" > /dev/null 2>&1 && echo "  GET /api/reports ✓" || true

# ForumController
curl -sf "$API/api/boards" > /dev/null 2>&1 && echo "  GET /api/boards ✓" || true
if [ ${#BOARD_IDS[@]} -gt 0 ]; then
  curl -sf "$API/api/board?boardId=${BOARD_IDS[0]}" > /dev/null 2>&1 && echo "  GET /api/board ✓" || true
fi
if [ ${#BOARD_IDS[@]} -gt 0 ]; then
  curl -sf "$API/api/threads?boardId=${BOARD_IDS[0]}" > /dev/null 2>&1 && echo "  GET /api/threads ✓" || true
fi
curl -sf "$API/api/threads/recently" > /dev/null 2>&1 && echo "  GET /api/threads/recently ✓" || true
if [ ${#THREAD_IDS[@]} -gt 0 ]; then
  curl -sf "$API/api/thread?threadId=${THREAD_IDS[0]}" > /dev/null 2>&1 && echo "  GET /api/thread ✓" || true
  curl -sf "$API/api/answers?threadId=${THREAD_IDS[0]}" > /dev/null 2>&1 && echo "  GET /api/answers ✓" || true
fi

# UploadsController
curl -sf "$API/api/folders" > /dev/null 2>&1 && echo "  GET /api/folders ✓" || true
FOLDER_ID=$(curl -sf "$API/api/folders" | python3 -c "import json,sys; d=json.load(sys.stdin); fl=d.get('docs',d if isinstance(d,list) else []); print(fl[0]['_id'] if fl else '')" 2>/dev/null || echo "")
if [ -n "$FOLDER_ID" ]; then
  curl -sf "$API/api/files?folderId=$FOLDER_ID" > /dev/null 2>&1 && echo "  GET /api/files ✓" || true
fi
curl -sf "$API/api/files/all" > /dev/null 2>&1 && echo "  GET /api/files/all ✓" || true
curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/files/all/admin" > /dev/null 2>&1 && echo "  GET /api/files/all/admin ✓" || true

# MessagesController
curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/dialogues" > /dev/null 2>&1 && echo "  GET /api/dialogues ✓" || true
curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/dialogue?userName=testadmin1" > /dev/null 2>&1 && echo "  GET /api/dialogue ✓" || true
# Get dialogueId for messages endpoint
DIALOGUE_ID=$(curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/dialogues" | python3 -c "import json,sys; d=json.load(sys.stdin); dl=d.get('docs',d if isinstance(d,list) else []); print(dl[0]['_id'] if dl else '')" 2>/dev/null || echo "")
if [ -n "$DIALOGUE_ID" ]; then
  curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/messages?dialogueId=$DIALOGUE_ID" > /dev/null 2>&1 && echo "  GET /api/messages ✓" || true
fi

# ProfileController
curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/profile" > /dev/null 2>&1 && echo "  GET /api/profile ✓" || true
curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/notifications" > /dev/null 2>&1 && echo "  GET /api/notifications ✓" || true

# ── WRITE endpoints (edit, like, ban, etc.) ──────────────────────────────────
echo "[MERN-PreSeed] Waiting for rate-limit window reset (20s)..."
sleep 5
echo "[MERN-PreSeed] Exercising write endpoints..."

# Like threads and answers
if [ ${#THREAD_IDS[@]} -gt 0 ]; then
  curl -sf -X PUT "$API/api/thread/like" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"threadId\":\"${THREAD_IDS[0]}\"}" > /dev/null 2>&1 && echo "  PUT /api/thread/like ✓" || true

  # Edit a thread (multer: multipart with postData)
  curl -sf -X PUT "$API/api/thread/edit" \
    -H "Authorization: Bearer $USER_TOKEN" \
    -F "postData={\"threadId\":\"${THREAD_IDS[0]}\",\"title\":\"Edited Title\",\"body\":\"This thread has been edited for testing.\"}" > /dev/null 2>&1 && echo "  PUT /api/thread/edit ✓" || true

  # Admin edit a thread (multer: multipart with postData, field=pined not pinned)
  curl -sf -X PUT "$API/api/thread/adminedit" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -F "postData={\"threadId\":\"${THREAD_IDS[0]}\",\"title\":\"Admin Edited\",\"body\":\"Admin edited this thread.\",\"pined\":true}" > /dev/null 2>&1 && echo "  PUT /api/thread/adminedit ✓" || true
fi

# Like an answer (get answer ID first)
if [ ${#THREAD_IDS[@]} -gt 0 ]; then
  ANS_ID=$(curl -sf "$API/api/answers?threadId=${THREAD_IDS[0]}" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('docs',d if isinstance(d,list) else [])[0]['_id'] if (d.get('docs',d if isinstance(d,list) else [])) else '')" 2>/dev/null || echo "")
  if [ -n "$ANS_ID" ]; then
    curl -sf -X PUT "$API/api/answer/like" \
      -H "Authorization: Bearer $ADMIN_TOKEN" \
      -H 'Content-Type: application/json' \
      -d "{\"answerId\":\"$ANS_ID\"}" > /dev/null 2>&1 && echo "  PUT /api/answer/like ✓" || true

    # Edit an answer (multer: multipart with postData)
    curl -sf -X PUT "$API/api/answer/edit" \
      -H "Authorization: Bearer $USER_TOKEN" \
      -F "postData={\"answerId\":\"$ANS_ID\",\"body\":\"Edited answer content\"}" > /dev/null 2>&1 && echo "  PUT /api/answer/edit ✓" || true
  fi
fi

# Edit a board (admin) - use unique short name to avoid 409 conflict
if [ ${#BOARD_IDS[@]} -gt 0 ]; then
  BNAME="gen-$(date +%s)"
  curl -sf -X PUT "$API/api/board/edit" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"boardId\":\"${BOARD_IDS[0]}\",\"name\":\"$BNAME\",\"title\":\"General Discussion (Updated)\",\"body\":\"Updated board description\",\"position\":1}" > /dev/null 2>&1 && echo "  PUT /api/board/edit ✓" || true
fi

# Profile: set online status
curl -sf -X PUT "$API/api/profile/setOnline" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"isOnline":true}' > /dev/null 2>&1 && echo "  PUT /api/profile/setOnline ✓" || true

# Profile: edit password (change and change back)
curl -sf -X PUT "$API/api/profile/password/edit" \
  -H "Authorization: Bearer $USER_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"password":"selab1623","newPassword":"temppass123"}' > /dev/null 2>&1 && echo "  PUT /api/profile/password/edit ✓" || true
# Change back
USER_TOKEN_TMP=$(login testadmin1 temppass123 2>/dev/null || echo "")
if [ -n "$USER_TOKEN_TMP" ]; then
  curl -sf -X PUT "$API/api/profile/password/edit" \
    -H "Authorization: Bearer $USER_TOKEN_TMP" \
    -H 'Content-Type: application/json' \
    -d '{"password":"temppass123","newPassword":"selab1623"}' > /dev/null 2>&1 || true
  echo "  Password changed back ✓"
  USER_TOKEN=$(login testadmin1 selab1623)
fi

# Profile: upload picture (multer with file)
echo "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAAC0lEQVQI12NgAAIABQAB" | base64 -d > /tmp/mern_test_avatar.png 2>/dev/null || echo "x" > /tmp/mern_test_avatar.png
curl -sf -X PUT "$API/api/profile/upload/picture" \
  -H "Authorization: Bearer $USER_TOKEN" \
  -F "file=@/tmp/mern_test_avatar.png" > /dev/null 2>&1 && echo "  PUT /api/profile/upload/picture ✓" || true

# Create a file upload (small text file)
echo "[MERN-PreSeed] Waiting for rate-limit window reset (20s)..."
sleep 5
echo "[MERN-PreSeed] Creating file uploads..."
FOLDER_ID=$(curl -sf "$API/api/folders" | python3 -c "import json,sys; d=json.load(sys.stdin); fl=d.get('docs',d if isinstance(d,list) else []); print(fl[0]['_id'] if fl else '')" 2>/dev/null || echo "")
if [ -n "$FOLDER_ID" ]; then
  # Create a small test file
  echo "Test file content for coverage" > /tmp/mern_test_upload.txt
  FILE_RESP=$(curl -sf -X POST "$API/api/file/create" \
    -H "Authorization: Bearer $USER_TOKEN" \
    -F "postData={\"folderId\":\"$FOLDER_ID\",\"title\":\"Test Upload\",\"body\":\"A test file upload\"}" \
    -F "file=@/tmp/mern_test_upload.txt" 2>/dev/null || echo '{}')
  FILE_ID=$(echo "$FILE_RESP" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('_id',d.get('file',{}).get('_id','')))" 2>/dev/null || echo "")
  if [ -n "$FILE_ID" ]; then
    echo "  File uploaded: $FILE_ID"

    # Get file
    curl -sf "$API/api/file?fileId=$FILE_ID" > /dev/null 2>&1 && echo "  GET /api/file ✓" || true

    # Like file
    curl -sf -X PUT "$API/api/file/like" \
      -H "Authorization: Bearer $ADMIN_TOKEN" \
      -H 'Content-Type: application/json' \
      -d "{\"fileId\":\"$FILE_ID\"}" > /dev/null 2>&1 && echo "  PUT /api/file/like ✓" || true

    # Edit file
    curl -sf -X PUT "$API/api/file/edit" \
      -H "Authorization: Bearer $USER_TOKEN" \
      -H 'Content-Type: application/json' \
      -d "{\"fileId\":\"$FILE_ID\",\"title\":\"Test Upload (Edited)\",\"body\":\"Edited file description\"}" > /dev/null 2>&1 && echo "  PUT /api/file/edit ✓" || true

    # Moderate file (admin)
    curl -sf -X PUT "$API/api/file/moderate" \
      -H "Authorization: Bearer $ADMIN_TOKEN" \
      -H 'Content-Type: application/json' \
      -d "{\"fileId\":\"$FILE_ID\",\"approved\":true}" > /dev/null 2>&1 && echo "  PUT /api/file/moderate ✓" || true

    # Download file
    curl -sf -X PUT "$API/api/file/download" \
      -H 'Content-Type: application/json' \
      -d "{\"fileId\":\"$FILE_ID\"}" > /dev/null 2>&1 && echo "  PUT /api/file/download ✓" || true

    # Get comments
    curl -sf "$API/api/file/comments?fileId=$FILE_ID" > /dev/null 2>&1 && echo "  GET /api/file/comments ✓" || true

    # Create comment
    COMMENT_RESP=$(curl -sf -X POST "$API/api/file/comment/create" \
      -H "Authorization: Bearer $USER_TOKEN" \
      -H 'Content-Type: application/json' \
      -d "{\"fileId\":\"$FILE_ID\",\"body\":\"Great file!\"}" 2>/dev/null || echo '{}')
    COMMENT_ID=$(echo "$COMMENT_RESP" | python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('_id',d.get('comment',{}).get('_id','')))" 2>/dev/null || echo "")
    if [ -n "$COMMENT_ID" ]; then
      echo "  Comment created: $COMMENT_ID"
      # Like comment
      curl -sf -X PUT "$API/api/file/comment/like" \
        -H "Authorization: Bearer $ADMIN_TOKEN" \
        -H 'Content-Type: application/json' \
        -d "{\"commentId\":\"$COMMENT_ID\"}" > /dev/null 2>&1 && echo "  PUT /api/file/comment/like ✓" || true
    fi

    # Upload second file for variety
    echo "Another test document" > /tmp/mern_test_upload2.txt
    curl -sf -X POST "$API/api/file/create" \
      -H "Authorization: Bearer $ADMIN_TOKEN" \
      -F "postData={\"folderId\":\"$FOLDER_ID\",\"title\":\"Admin Upload\",\"body\":\"Admin uploaded file\"}" \
      -F "file=@/tmp/mern_test_upload2.txt" > /dev/null 2>&1 && echo "  File #2 uploaded ✓" || true
  else
    echo "  File upload failed: ${FILE_RESP:0:100}"
  fi
fi

# Edit a folder (admin)
if [ -n "$FOLDER_ID" ]; then
  FNAME="docs-$(date +%s)"
  curl -sf -X PUT "$API/api/folder/edit" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"folderId\":\"$FOLDER_ID\",\"name\":\"$FNAME\",\"title\":\"Documents (Updated)\",\"body\":\"Updated folder\",\"position\":1}" > /dev/null 2>&1 && echo "  PUT /api/folder/edit ✓" || true

  # Get folder by ID
  curl -sf "$API/api/folder?folderId=$FOLDER_ID" > /dev/null 2>&1 && echo "  GET /api/folder ✓" || true
fi

# Ban/Unban a user (admin creates temp user, bans, unbans)
echo "[MERN-PreSeed] Waiting for rate-limit window reset (20s)..."
sleep 5
echo "[MERN-PreSeed] Testing ban operations..."
# Get tempbanuser ID from admin API (login might fail if already banned)
curl -sf -X POST "$API/auth/register" \
  -H 'Content-Type: application/json' \
  -d '{"username":"tempbanuser","email":"tempban@test.com","password":"selab1623"}' > /dev/null 2>&1 || true
BAN_USER_ID=$(curl -sf "$API/api/users" | python3 -c "
import json,sys
d = json.load(sys.stdin)
users = d.get('docs', []) if isinstance(d, dict) else d if isinstance(d, list) else []
for u in users:
    if u.get('name') == 'tempbanuser':
        print(u['_id'])
        break
" 2>/dev/null || echo "")
if [ -n "$BAN_USER_ID" ]; then
  # Create ban (needs expiresAt)
  EXPIRES=$(date -d '+7 days' -Iseconds 2>/dev/null || date -v+7d -Iseconds 2>/dev/null || echo "2099-01-01T00:00:00")
  curl -sf -X POST "$API/api/ban/create" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"userId\":\"$BAN_USER_ID\",\"reason\":\"Testing ban functionality\",\"expiresAt\":\"$EXPIRES\"}" > /dev/null 2>&1 && echo "  POST /api/ban/create ✓" || true

  # Get ban
  curl -sf "$API/api/ban?userId=$BAN_USER_ID" > /dev/null 2>&1 && echo "  GET /api/ban ✓" || true

  # Unban
  curl -sf -X DELETE "$API/api/ban/delete" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"userId\":\"$BAN_USER_ID\"}" > /dev/null 2>&1 && echo "  DELETE /api/ban/delete ✓" || true

  # Delete ban history entry (get banId first)
  BAN_ID=$(curl -sf "$API/api/bans" | python3 -c "
import json,sys; d=json.load(sys.stdin)
bans = d.get('docs',[]) if isinstance(d,dict) else d if isinstance(d,list) else []
for b in bans:
    print(b['_id']); break
" 2>/dev/null || echo "")
  if [ -n "$BAN_ID" ]; then
    curl -sf -X DELETE "$API/api/ban/history/delete" \
      -H "Authorization: Bearer $ADMIN_TOKEN" \
      -H 'Content-Type: application/json' \
      -d "{\"banId\":\"$BAN_ID\"}" > /dev/null 2>&1 && echo "  DELETE /api/ban/history/delete ✓" || true
  fi
fi

# Edit role (admin promotes testadmin1 to admin)
if [ -n "$USER_ID" ]; then
  curl -sf -X PUT "$API/api/role/edit" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"userId\":\"$USER_ID\",\"role\":2}" > /dev/null 2>&1 && echo "  PUT /api/role/edit ✓" || true
  # Restore role
  curl -sf -X PUT "$API/api/role/edit" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"userId\":\"$USER_ID\",\"role\":1}" > /dev/null 2>&1 || true
fi

# Delete notifications (testadmin1)
curl -sf -X DELETE "$API/api/notifications/delete" \
  -H "Authorization: Bearer $USER_TOKEN" > /dev/null 2>&1 && echo "  DELETE /api/notifications/delete ✓" || true

# Delete reports (admin)
curl -sf -X DELETE "$API/api/reports/delete" \
  -H "Authorization: Bearer $ADMIN_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{}' > /dev/null 2>&1 && echo "  DELETE /api/reports/delete ✓" || true

# Thread: clear answers (admin, on a thread with answers)
if [ ${#THREAD_IDS[@]} -gt 1 ]; then
  curl -sf -X DELETE "$API/api/thread/clear" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"threadId\":\"${THREAD_IDS[1]}\"}" > /dev/null 2>&1 && echo "  DELETE /api/thread/clear ✓" || true
fi

# Delete a message (get dialogue + message IDs)
if [ -n "$DIALOGUE_ID" ]; then
  MSG_LIST=$(curl -sf -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/messages?dialogueId=$DIALOGUE_ID" 2>/dev/null || echo '{}')
else
  MSG_LIST='{}'
fi
MSG_ID=$(echo "$MSG_LIST" | python3 -c "
import json,sys
d = json.load(sys.stdin)
grps = d.get('docs', []) if isinstance(d, dict) else []
for g in grps:
    for m in g.get('messages', []):
        print(m['_id']); sys.exit(0)
" 2>/dev/null || echo "")
if [ -n "$MSG_ID" ]; then
  # Extract groupId and dialogueId from the same message group
  DEL_INFO=$(echo "$MSG_LIST" | python3 -c "
import json,sys
d = json.load(sys.stdin)
grps = d.get('docs', []) if isinstance(d, dict) else []
for g in grps:
    msgs = g.get('messages', [])
    if msgs:
        print(g.get('groupId',''))
        print(msgs[0].get('dialogueId',''))
        break
" 2>/dev/null || echo "")
  GRP_ID=$(echo "$DEL_INFO" | head -1)
  DIAL_ID=$(echo "$DEL_INFO" | tail -1)
  curl -sf -X DELETE "$API/api/message/delete" \
    -H "Authorization: Bearer $ADMIN_TOKEN" \
    -H 'Content-Type: application/json' \
    -d "{\"dialogueId\":\"$DIAL_ID\",\"groupId\":\"$GRP_ID\",\"messageId\":\"$MSG_ID\"}" > /dev/null 2>&1 && echo "  DELETE /api/message/delete ✓" || true
fi

# Search with various queries
for q in "test" "forum" "admin" "general"; do
  curl -sf "$API/api/search?query=$q" > /dev/null 2>&1 || true
  curl -sf "$API/api/search?query=$q&type=threads" > /dev/null 2>&1 || true
  curl -sf "$API/api/search?query=$q&type=answers" > /dev/null 2>&1 || true
done
echo "  Search queries exercised ✓"

# ══════════════════════════════════════════════════════════════════════════════
# Phase 3: Error-case / edge-case calls to hit validation branches
# NOTE: Multer endpoints (thread/edit, answer/create, answer/edit, adminedit,
#       file/create, message/create) with bad ObjectIds crash Express via
#       ERR_HTTP_HEADERS_SENT. Only safe (JSON-body + GET) calls below.
# ══════════════════════════════════════════════════════════════════════════════
echo ""
echo "[MERN-PreSeed] Phase 3: Triggering validation & error branches..."
sleep 3

# ── Auth error paths (ALL SAFE) ──────────────────────────────────────────────
curl -s -X POST "$API/auth/login" -H 'Content-Type: application/json' -d '{"username":"admin","password":"wrong"}' > /dev/null 2>&1 || true
curl -s -X POST "$API/auth/login" -H 'Content-Type: application/json' -d '{}' > /dev/null 2>&1 || true
curl -s -X POST "$API/auth/register" -H 'Content-Type: application/json' -d '{"username":"admin","email":"new@test.com","password":"pass123"}' > /dev/null 2>&1 || true
curl -s -X POST "$API/auth/register" -H 'Content-Type: application/json' -d '{"username":"newuser999","email":"testadmin1@test.com","password":"pass123"}' > /dev/null 2>&1 || true
curl -s -X POST "$API/auth/register" -H 'Content-Type: application/json' -d '{"username":""}' > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer invalid_token_here" "$API/api/profile" > /dev/null 2>&1 || true
echo "  Auth error paths ✓"

# ── Forum error paths (safe multer creates + JSON-body only) ─────────────────
# Thread create with bad board (multer, SAFE — tested)
curl -s -X POST "$API/api/thread/create" -H "Authorization: Bearer $USER_TOKEN" -F 'postData={"boardId":"000000000000000000000000","title":"x","body":"y"}' > /dev/null 2>&1 || true
# Thread create with empty fields (multer, SAFE — tested)
curl -s -X POST "$API/api/thread/create" -H "Authorization: Bearer $USER_TOKEN" -F 'postData={"boardId":""}' > /dev/null 2>&1 || true
# Thread create without auth (multer, SAFE — tested)
curl -s -X POST "$API/api/thread/create" -F 'postData={"boardId":"x","title":"x","body":"y"}' > /dev/null 2>&1 || true
# Like non-existent thread (JSON, SAFE — tested)
curl -s -X PUT "$API/api/thread/like" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"threadId":"000000000000000000000000"}' > /dev/null 2>&1 || true
# Delete thread by admin (different owner path)
if [ ${#THREAD_IDS[@]} -gt 2 ]; then
  curl -s -X DELETE "$API/api/thread/delete" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d "{\"threadId\":\"${THREAD_IDS[2]}\"}" > /dev/null 2>&1 || true
fi
# Delete non-existent thread (JSON, SAFE — tested)
curl -s -X DELETE "$API/api/thread/delete" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"threadId":"000000000000000000000000"}' > /dev/null 2>&1 || true
# Delete non-existent answer (JSON, SAFE — tested)
curl -s -X DELETE "$API/api/answer/delete" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"answerId":"000000000000000000000000"}' > /dev/null 2>&1 || true
# Board create with missing fields (JSON, SAFE — tested)
curl -s -X POST "$API/api/board/create" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{}' > /dev/null 2>&1 || true
# Board create by non-admin (JSON, SAFE — tested)
curl -s -X POST "$API/api/board/create" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"name":"userboard","title":"User Board","body":"test","position":99}' > /dev/null 2>&1 || true
# Edit non-existent board (JSON, SAFE)
curl -s -X PUT "$API/api/board/edit" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"boardId":"000000000000000000000000","name":"x","title":"x","body":"x","position":1}' > /dev/null 2>&1 || true
# Delete board (JSON)
if [ ${#BOARD_IDS[@]} -gt 2 ]; then
  curl -s -X DELETE "$API/api/board/delete" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d "{\"boardId\":\"${BOARD_IDS[2]}\"}" > /dev/null 2>&1 || true
fi
echo "  Forum error paths ✓"

# ── Uploads error paths (JSON-body only — no multer bad-ID calls) ────────────
# File create without auth (multer, SAFE — tested: fails at auth check)
curl -s -X POST "$API/api/file/create" -F 'postData={"folderId":"x","title":"x","body":"x"}' > /dev/null 2>&1 || true
# Like non-existent file (JSON, SAFE — tested)
curl -s -X PUT "$API/api/file/like" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"fileId":"000000000000000000000000"}' > /dev/null 2>&1 || true
# Edit non-existent file (JSON, SAFE — tested)
curl -s -X PUT "$API/api/file/edit" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"fileId":"000000000000000000000000","title":"x","body":"y"}' > /dev/null 2>&1 || true
# Moderate by non-admin (JSON, SAFE)
if [ -n "${FILE_ID:-}" ]; then
  curl -s -X PUT "$API/api/file/moderate" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d "{\"fileId\":\"$FILE_ID\"}" > /dev/null 2>&1 || true
fi
# Download non-existent file (JSON, SAFE)
curl -s -X PUT "$API/api/file/download" -H 'Content-Type: application/json' -d '{"fileId":"000000000000000000000000"}' > /dev/null 2>&1 || true
# Comment on non-existent file (JSON, SAFE — tested)
curl -s -X POST "$API/api/file/comment/create" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"fileId":"000000000000000000000000","body":"x"}' > /dev/null 2>&1 || true
# Delete non-existent comment (JSON, SAFE — tested)
curl -s -X DELETE "$API/api/file/comment/delete" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"commentId":"000000000000000000000000"}' > /dev/null 2>&1 || true
# Delete actual comment (if we created one)
if [ -n "${COMMENT_ID:-}" ]; then
  curl -s -X DELETE "$API/api/file/comment/delete" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d "{\"commentId\":\"$COMMENT_ID\"}" > /dev/null 2>&1 || true
fi
# Folder create with missing fields (JSON, SAFE — tested)
curl -s -X POST "$API/api/folder/create" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{}' > /dev/null 2>&1 || true
# Delete a spare folder (JSON, SAFE)
SPARE_FOLDER=$(curl -sf "$API/api/folders" | python3 -c "import json,sys; d=json.load(sys.stdin); fl=d.get('docs',d if isinstance(d,list) else []); print(fl[-1]['_id'] if len(fl)>1 else '')" 2>/dev/null || echo "")
if [ -n "$SPARE_FOLDER" ]; then
  curl -s -X DELETE "$API/api/folder/delete" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d "{\"folderId\":\"$SPARE_FOLDER\"}" > /dev/null 2>&1 || true
fi
# Delete non-existent folder (JSON, SAFE — tested)
curl -s -X DELETE "$API/api/folder/delete" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"folderId":"000000000000000000000000"}' > /dev/null 2>&1 || true
echo "  Uploads error paths ✓"

# ── General/admin error paths (ALL JSON, ALL SAFE — tested) ──────────────────
# Ban non-existent user
curl -s -X POST "$API/api/ban/create" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"userId":"000000000000000000000000","reason":"test","body":"test","expiresAt":"2099-01-01T00:00:00"}' > /dev/null 2>&1 || true
# Ban without admin
curl -s -X POST "$API/api/ban/create" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"userId":"000000000000000000000000","reason":"test","body":"test","expiresAt":"2099-01-01T00:00:00"}' > /dev/null 2>&1 || true
# Edit role without admin
curl -s -X PUT "$API/api/role/edit" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"userId":"000000000000000000000000","role":3}' > /dev/null 2>&1 || true
# Edit role non-existent user
curl -s -X PUT "$API/api/role/edit" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"userId":"000000000000000000000000","role":1}' > /dev/null 2>&1 || true
# Delete user (create spare, then delete)
curl -s -X POST "$API/auth/register" -H 'Content-Type: application/json' -d '{"username":"deleteuser","email":"del@test.com","password":"selab1623"}' > /dev/null 2>&1 || true
DEL_UID=$(curl -sf "$API/api/users" | python3 -c "
import json,sys
d=json.load(sys.stdin)
ul=d if isinstance(d,list) else d.get('docs',[])
for u in ul:
    if u.get('name')=='deleteuser': print(u['_id']); break
" 2>/dev/null || echo "")
if [ -n "$DEL_UID" ]; then
  curl -s -X DELETE "$API/api/user/delete" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d "{\"userId\":\"$DEL_UID\"}" > /dev/null 2>&1 || true
fi
# Delete non-existent user
curl -s -X DELETE "$API/api/user/delete" -H "Authorization: Bearer $ADMIN_TOKEN" -H 'Content-Type: application/json' -d '{"userId":"000000000000000000000000"}' > /dev/null 2>&1 || true
# Report with missing fields
curl -s -X POST "$API/api/report/create" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{}' > /dev/null 2>&1 || true
echo "  General/admin error paths ✓"

# ── Messages error paths (only no-auth multer + JSON delete) ─────────────────
# Message without auth (multer, SAFE — fails at auth check)
curl -s -X POST "$API/api/message/create" -F 'postData={"to":"x","body":"y"}' > /dev/null 2>&1 || true
# Delete message with wrong IDs (JSON, SAFE — tested)
curl -s -X DELETE "$API/api/message/delete" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"dialogueId":"000000000000000000000000","groupId":"x","messageId":"000000000000000000000000"}' > /dev/null 2>&1 || true
echo "  Messages error paths ✓"

# ── Profile error paths (ALL JSON, ALL SAFE — tested) ────────────────────────
curl -s -X PUT "$API/api/profile/password/edit" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"password":"wrongpassword","newPassword":"xxx"}' > /dev/null 2>&1 || true
curl -s -X PUT "$API/api/profile/password/edit" -H "Authorization: Bearer $USER_TOKEN" -H 'Content-Type: application/json' -d '{"password":"selab1623"}' > /dev/null 2>&1 || true
echo "  Profile error paths ✓"

# ── GET with invalid params (ALL SAFE — tested) ──────────────────────────────
curl -s "$API/api/thread?threadId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s "$API/api/board?boardId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s "$API/api/answers?threadId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s "$API/api/file?fileId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s "$API/api/folder?folderId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s "$API/api/files?folderId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user?userName=nonexistent999" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/stats?userId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/threads?userId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/answers?userId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/bans?userId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/authHistory?userId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/user/authHistory/search?ip=192.168.999.999" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/dialogue?userName=nonexistent999" > /dev/null 2>&1 || true
curl -s -H "Authorization: Bearer $ADMIN_TOKEN" "$API/api/messages?dialogueId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s "$API/api/search?query=" > /dev/null 2>&1 || true
curl -s "$API/api/search?query=test&type=threads" > /dev/null 2>&1 || true
curl -s "$API/api/search?query=test&type=answers" > /dev/null 2>&1 || true
curl -s "$API/api/board?name=nonexistent_board" > /dev/null 2>&1 || true
curl -s "$API/api/ban?userId=000000000000000000000000" > /dev/null 2>&1 || true
curl -s "$API/api/file/comments?fileId=000000000000000000000000" > /dev/null 2>&1 || true
echo "  GET with invalid params ✓"

echo ""
echo "[MERN-PreSeed] Phase 3 complete (error/edge-case branches exercised)"

# ── Summary ─────────────────────────────────────────────────────────────────
echo ""
echo "[MERN-PreSeed] Done! Content created & API exercised:"
echo "  Boards:  ${#BOARD_IDS[@]}"
echo "  Threads: ${#THREAD_IDS[@]}"
echo "  Answers: ~$(( ${#THREAD_IDS[@]} * 2 ))"
echo "  Folders: 3"
echo "  Messages: 5"
echo "  + GET/PUT/DELETE endpoints exercised"
echo ""

# ── Quick coverage check ─────────────────────────────────────────────────────
COVERAGE_URL="${ISTANBUL_COVERAGE_URL:-http://localhost:3005}"
COV=$(curl -sf "$COVERAGE_URL/coverage/object" 2>/dev/null | python3 -c "
import json,sys
data = json.load(sys.stdin)
ts=tc=0
for f,i in data.items():
    s=i.get('s',{})
    ts+=len(s); tc+=sum(1 for v in s.values() if v>0)
print(f'{tc}/{ts} ({100*tc/ts:.1f}%)')
" 2>/dev/null || echo "N/A")
echo "[MERN-PreSeed] Coverage after seeding: $COV statements"
