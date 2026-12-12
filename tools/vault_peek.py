#!/usr/bin/env python3
"""보관함(Firebase privateVault) 열람용 도구 — 복호화 결과에서 단어 목록만 요약한다.
비밀번호는 인자로 받고, 출력에는 개인정보 전체를 찍지 않는다."""
import base64, json, sys, urllib.request
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

DB = "https://special-timetable-sh-default-rtdb.asia-southeast1.firebasedatabase.app/timetable/privateVault.json"
SALT = base64.b64decode("ZYj9dK9lGG9RggyOuQiOjg==")
ITER = 210000
AAD = b"set.private.vault.v1"

def derive(pw):
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=SALT, iterations=ITER)
    return kdf.derive(pw.encode())

def load():
    with urllib.request.urlopen(DB) as r:
        return json.load(r)

def decrypt(rec, pw):
    key = derive(pw)
    ct = base64.b64decode(rec["ct"])
    iv = base64.b64decode(rec["iv"])
    return json.loads(AESGCM(key).decrypt(iv, ct, AAD).decode())

def main():
    pw = sys.argv[1] if len(sys.argv) > 1 else ""
    rec = load()
    print("record at:", rec.get("at"), "ct bytes:", len(base64.b64decode(rec["ct"])))
    data = decrypt(rec, pw)
    print("fields:", sorted(data.keys()))
    print("vocabClean:", data.get("vocabClean"))
    print("counts: journal", len(data.get("journal") or []), "todos", len(data.get("todos") or []),
          "wish", len((data.get("budget") or {}).get("items") or []), "vocab", len(data.get("vocab") or []))
    for w in data.get("vocab") or []:
        print(" -", json.dumps(w, ensure_ascii=False))
    print("geminiKey present:", bool(data.get("geminiKey")))

if __name__ == "__main__":
    main()
