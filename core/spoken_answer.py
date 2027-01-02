"""
core/spoken_answer.py — Was that a yes?

Checked by the app itself, on the user's own words, before something is sent.
Only a plain yes counts. A word that could mean no, wait or something else wins
over every yes in the same sentence, so a doubtful answer never sends anything.
"""
from __future__ import annotations

import re
from typing import Optional

_YES = set("""
yes yeah yep yup yess yea ya sure ok okay okey alright correct absolutely definitely confirm confirmed send proceed
haan han haa ha hanji haanji ji bilkul theek thik bhej bhejo bhejdo bhejdijiye kardo
हाँ हां हा जी बिल्कुल ठीक भेज भेजो भेजिए ہاں جی হ্যাঁ হ্যা ஆம் అవును ಹೌದು അതെ હા ਹਾਂ हो होय
ja jawohl klar genau gern gerne jep doch si sí sì claro vale dale oui ouais accord sim jo jup tak da да ага evet tamam نعم ايوه أيوه بله
ναι ano áno igen joo kyllä iya vâng có כן ใช่ はい うん ええ 네 예 응 是 是的 好 好的 对 發送 发送 发吧
""".split())
_YES_PHRASES = re.compile(r"\b(?:go ahead|do it|go for it|looks good|sounds good|that s right|that s fine|kar do|de do)\b")
_NO = set("""
no nope nah not never none dont cancel stop wait hold later actually wrong unsure maybe delete remove
nahi nahin nai mat ruko ruk baad lekin नहीं नही मत रुको रुक बाद लेकिन نہیں مت না নয় இல்லை వద్దు ಬೇಡ വേണ്ട ના ਨਹੀਂ नको
nein nicht nee niet non pas não nao nie nej nei ne нет не hayır hayir لا όχι nem ei tidak jangan không לא
abbrechen warte aber sondern espera pero para cambia cancela attends mais annule aspetta però ma annulla mas wacht maar стой подожди но
""".split())
# "Yes, only the zip files" is not a yes to the plan as it stands, and not a plain no either: the plan has to change.
_DIFFERENT = set("""
but only just except excluding without instead change rather leave skip sirf bas lekin magar सिर्फ केवल लेकिन nur aber ohne außer sondern
solo sólo solamente excepto sin seulement sauf sans soltanto tranne senza somente exceto sem alleen behalve zonder tylko только кроме sadece فقط
""".split())
_JUST_DO = re.compile(r"\bjust (?=do it|go|send|start|proceed|yes)")
# Hexvert's own question, heard through the speakers.
_ASKING = re.compile(r"\b(?:shall|should|do you|would you|want me|can you|could you)\b")
_NO_INSIDE = ("不", "没", "別", "别", "等", "いいえ", "だめ", "ダメ", "待って", "やめ", "ない", "아니", "안 ", "잠깐", "ไม่")
_YES_INSIDE = ("はい", "お願い", "送って", "发吧", "发送", "好的", "是的", "보내", "네", "ใช่")


def yes_or_no(text: str) -> Optional[bool]:
    """True for a clear yes, False when anything in it speaks against, None when it is neither or wants something else."""
    text = re.sub(r"n['’]t\b", " not", str(text or "").lower())
    plain = " ".join(re.sub(r"[^\w\s\u0300-\u036f\u0900-\u0dff\u0e00-\u0e7f]|_", " ", text).split())
    words = set(_JUST_DO.sub("", plain).split())
    if words & _DIFFERENT:
        return None
    if words & _NO or any(part in plain for part in _NO_INSIDE):
        return False
    if _ASKING.search(plain):
        return None
    if words & _YES or _YES_PHRASES.search(plain) or any(part in plain for part in _YES_INSIDE):
        return True
    return None
