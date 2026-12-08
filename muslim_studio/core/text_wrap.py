"""Dengeli satır sarma: tek kelimelik "öksüz" satırları engeller.

Kullanıcı geri bildirimi (17 sn'lik videodan):

* Satır sonunda tek başına kalan kelimeler ("vardır.", "yönel.") kötü görünüyor.
* Tercih: noktalama/virgülden kır, satırları dengeli dağıt.

Yaklaşım: dinamik programlama (DP) ile satır kırma — Knuth–Plass'ın basitleştirilmiş
hâli. Maliyet = satır doluluk sapmasının karesi + cezalar:

* Son satırda tek kelime → büyük ceza (öksüz).
* Satır sonu noktalama değilse küçük ceza; noktalama ise bonus.
* Satır çok kısa ise (< %55 doluluk) ceza.
"""
from __future__ import annotations

from .fonts import text_width

#: Öksüz cezası (tek kelimelik son satır)
ORPHAN_PENALTY = 4000.0
#: Doluluk sapması ağırlığı
FILL_WEIGHT = 12.0
#: Noktalamadan kırma bonusu (negatif maliyet)
PUNCT_BONUS = -22.0
#: Satır sonu noktalama işaretleri
_BREAK_CHARS = (",", ";", ":", "—", "–", "…", ".", "!", "?")

#: Bu kelimeler satır sonunda kalmamalı (Türkçe bağlaç/edat/yardımcı fiiller)
DANGLING_WORDS = {
    "ve", "veya", "ile", "ki", "de", "da", "mi", "mı", "mu", "mü", "bir", "bu", "şu",
    "o", "için", "gibi", "kadar", "daha", "en", "çok", "ama", "fakat", "ancak",
    "çünkü", "eğer", "ise", "hem", "ya", "yani", "üzere", "göre", "sonra", "önce",
    "değil", "var", "yok", "her", "hiç",
}


def _ends_with_punct(word: str) -> bool:
    return bool(word) and word.endswith(_BREAK_CHARS)


def _starts_lower_break(word: str) -> bool:
    """Bağlaçla başlayan satır (ör. "ve yalnız...") hafif tercih edilir."""
    return word.lower().strip(",.;:") in DANGLING_WORDS


def wrap_balanced(text: str, font, max_width: int, *, orphan_penalty: float = ORPHAN_PENALTY,
                  fill_weight: float = FILL_WEIGHT) -> list[str]:
    """Metni dengeli, öksüzsüz satırlara böler.

    Tek kelime satıra sığmıyorsa (çok uzun kelime) karakterden bölünür.
    """
    text = (text or "").strip()
    if not text:
        return []
    words = text.split()
    if not words:
        return []
    widths = [text_width(font, word) for word in words]
    space = text_width(font, " ")
    if max(widths) > max_width:
        return _wrap_by_chars(text, words, widths, max_width, space, font)
    if len(words) == 1:
        return words

    count = len(words)
    # prefix[k] = 0..k-1 kelimelerinin genişliği (boşluklar dahil)
    prefix = [0] * (count + 1)
    for i, width in enumerate(widths):
        prefix[i + 1] = prefix[i] + width + (space if i else 0)

    def line_width(i: int, j: int) -> int:      # words[i:j]
        return prefix[j] - prefix[i] - (space if i else 0)

    infinity = float("inf")
    best = [infinity] * (count + 1)
    back = [-1] * (count + 1)
    best[0] = 0.0
    for j in range(1, count + 1):
        for i in range(j - 1, -1, -1):
            width = line_width(i, j)
            if width > max_width and j - i > 1:
                break
            if best[i] == infinity:
                continue
            fill = width / max(1, max_width)
            cost = best[i] + fill_weight * ((1.0 - fill) ** 2) * 100.0
            words_in_line = j - i
            if words_in_line == 1 and j != count:
                cost += 260.0                     # tek kelimelik satır (son hariç)
            if j == count and words_in_line == 1 and count > 1:
                cost += orphan_penalty            # öksüz son satır
            if j < count:
                last_word = words[j - 1]
                if _ends_with_punct(last_word):
                    cost += PUNCT_BONUS
                if last_word.lower() in DANGLING_WORDS:
                    cost += 140.0                 # satır sonunda asılı kalmasın
                if _starts_lower_break(words[j]):
                    cost -= 8.0
                if fill < 0.55:
                    cost += 60.0                  # çok kısa satır
            if cost < best[j]:
                best[j] = cost
                back[j] = i
    if back[count] < 0:                            # güvenlik ağı
        return _greedy(text, font, max_width)
    lines: list[str] = []
    j = count
    while j > 0:
        i = back[j]
        lines.append(" ".join(words[i:j]))
        j = i
    lines.reverse()
    return _fix_orphans(lines, font, max_width)


def _fix_orphans(lines: list[str], font, max_width: int) -> list[str]:
    """DP sonrası son çare: son satır tek kelimeyse önceki satırdan kelime al."""
    if len(lines) < 2:
        return lines
    for _ in range(3):
        if len(lines[-1].split()) > 1:
            break
        previous = lines[-2].split()
        if len(previous) < 2:
            break
        moved = f"{previous[-1]} {lines[-1]}"
        if text_width(font, moved) <= max_width:
            lines[-2] = " ".join(previous[:-1])
            lines[-1] = moved
        else:
            break
    return [line for line in lines if line.strip()]


def _greedy(text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    current = ""
    for word in text.split():
        trial = f"{current} {word}".strip()
        if text_width(font, trial) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def _wrap_by_chars(text: str, words: list[str], widths: list[int], max_width: int,
                   space: int, font) -> list[str]:
    """Çok uzun tek kelime varsa karakterden böl (kelime ortası kırılabilir)."""
    lines: list[str] = []
    current = ""
    for word, width in zip(words, widths):
        if width > max_width:
            if current:
                lines.append(current)
                current = ""
            piece = ""
            for ch in word:
                if text_width(font, piece + ch) <= max_width or not piece:
                    piece += ch
                else:
                    lines.append(piece)
                    piece = ch
            current = piece
            continue
        trial = f"{current} {word}".strip()
        if text_width(font, trial) <= max_width or not current:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def has_orphan(lines: list[str]) -> bool:
    """Son satırda tek kelime var mı?"""
    return bool(lines) and len(lines[-1].split()) == 1 and len(lines) > 1


__all__ = ["wrap_balanced", "has_orphan", "DANGLING_WORDS", "ORPHAN_PENALTY"]
