"""Related highlights: passages from other books that share unusual words with one highlight.

A word is unusual when few highlights in the library have it, so no list of common words
is needed for the main language. A language with only a small share of the highlights
needs one, or its everyday words look rare.
"""
import math
import re
import unicodedata
from collections import namedtuple

from app.utils import fold_text

MIN_SHARED = 2     # Unusual words two passages must have in common.
MAX_SHARE = 0.01   # An unusual word is in at most this share of the highlights,
MIN_CAP = 5        # or in this many, for a small library.
MIN_LENGTH = 3

# Letters, with apostrophes inside: "O'Brien", "keeper's", "wouldn't".
_WORD = re.compile(r"[^\W\d_]+(?:'[^\W\d_]+)*")
_CONTRACTIONS = {"t", "re", "ve", "ll", "d", "m"}

# Everyday words that can look rare: their language (Hungarian) or register is a small part
# of the library, or the library is small.
STOPWORDS = frozenset(fold_text("""
    abban abba abból addig ahogy ahol ahonnan ahova akár akárcsak akkor akkora aki akik
    akit akiket akinek aközben alá alapján alatt által általában amely amelyek amelyet
    amelyben ami amik amikor amíg amint amit amiket amire amiről amivel amennyiben
    amennyire annak annál annyi annyira arra arról attól azért aztán azon azonban azonnal
    azok azokat azoknak azt azzal az ez ebben ebbe ebből eddig egész egy egyik egyes
    egyetlen egyre egyszer egyszerre egyszerűen egyáltalán együtt ehhez ekkor el elég
    elé előbb előre előtt első emiatt ennek ennél ennyi erre erről esetleg ettől ezáltal
    ezek ezeket ezeknek ezen ezért ezt ezzel fel felé felett fog fogja fogják fognak
    fogok hanem hát hiába hiszen hogy hogyan hol honnan hova igaz igazán így illetve
    inkább innen is itt jó jól kell kellene kellett kettő két kevés kevésbé ki kis
    komoly korábban körül között közül külön különösen le lehet lehetett lehetne lenne
    lennie lesz lett lévő maga magad magam magát magukat magunkat maguk majd már más
    másik mások máshol még meg mellett mely melyek melyet mert merre mert mi miatt mik
    mikor milyen minden mindenki mindenkit mindent mindez mindig mindkét mint mintha mit
    mivel mögött most muszáj nagy nagyobb nagyon nagyot ne neked nekem neki nekik nekünk
    nem nincs nincsen oda olyan olyankor olyat ott ön önmaga önmagát össze pedig persze
    például rá rajta rögtön saját se sem semmi semmit senki soha sok sokan sokat sokkal
    sőt száma szerint szinte talán tehát teljesen tenni tesz tovább továbbá tud tudja
    tudnak tudni tudod tulajdonképpen túl úgy ugyan ugyanakkor ugyanaz ugyanis ugye újra
    után utána utolsó vagy vagyis vagyok vagyunk vajon valaha valahol valaki valami
    valamit valamilyen valóban van vannak vele velük vissza viszont volna volt voltak
    azaz annyit ennyit ilyen ilyenkor ilyet őket ők neked sincs sincsenek sorra valamint
    akarsz akar akarja akarnak akarok csak csupán

    the and that this with for are was not but you your have has had from they them their
    there then than his her him she its our all any one two can could will would should
    been were what when which who whom how why where some such only other also just like
    into out about over more most very much many even because does did doing being

    ember embert emberi emberek embereket embereknek emberben világ világot világban világon
    világának élet életet életben életünk életük élete dolog dolgot dolgok dolgokat idő időt
    időben ideje nap napot napon év évet évben évek éve rész része részét részben mód módon
    módja hely helyet helyen eset esetben esetén kérdés kérdése példa példát fontos lehetőség
    lehetséges képes szükség szükséges első második új régi saját egyszerű nehéz könnyű
    nagyobb legnagyobb legjobb jobb rossz rosszabb legalább mondta mondja mondani mond látni
    látja lát tudás tudjuk tudom tudta akarta kezd kezdett válik vált marad maradt ad adni
    kap kapni vesz venni megy menni jön jönni hoz él élni érez érzi gondol gondolja gondolni
    hisz hiszem jelent jelenti számára számomra magunk önmagunk vagyunk voltam lettem leszek
    lesznek lennének lehetnek kellett kellene tették tett teszi tenni valamennyi többé többet
    többi többség legtöbb kevesebb egymás egymást egymással egymásnak mindenkinek semmilyen
    bármi bármit bármilyen bárki amilyen amennyi ugyanígy éppen épp még mégis mégsem
    csupán szintén viszont ráadásul tehát ezért azért mivel miként illetőleg

    hence thus whereas whilst thereby therein thereof whereby wherein hitherto moreover
    furthermore nevertheless nonetheless notwithstanding albeit
""").split())

# length_of is a highlight's number of words. Only its text is kept, not the words: they
# would be most of the index's memory, and rank() needs them for one highlight at a time.
Index = namedtuple("Index", "book_of text_of length_of passage_of postings weights")


def words(text):
    """The words of `text` worth comparing: {folded: as written, in lower case}."""
    found = {}
    for _, folded, written in _matches(_compose(text)):
        found.setdefault(folded, written)
    return found


def _compose(text):
    # NFC, because a separate accent isn't a letter and would cut the word in two.
    return unicodedata.normalize("NFC", text or "")


def _matches(text):
    """(match, folded, as written) for each word of composed `text` worth comparing."""
    # The replacement keeps every position, so a match's span fits `text` too.
    for match in _WORD.finditer(text.replace("’", "'")):
        parts = match.group().split("'")
        suffix = parts[-1].lower() if len(parts) > 1 else None
        if suffix in _CONTRACTIONS:
            continue
        if suffix == "s":
            parts = parts[:-1]
        written = "'".join(parts).lower()
        folded = fold_text(written)
        if len(folded) >= MIN_LENGTH and folded not in STOPWORDS:
            yield match, folded, written


def mark(text, shared):
    """`text` cut into [(part, shared word or None)], to style the `shared` words in it."""
    text = _compose(text)
    wanted = {fold_text(word): word for word in shared}
    parts, end = [], 0
    for match, folded, _ in _matches(text):
        if folded in wanted:
            parts.append((text[end:match.start()], None))
            parts.append((text[match.start():match.end()], wanted[folded]))
            end = match.end()
    parts.append((text[end:], None))
    return [part for part in parts if part[0]]


def color_words(cards, count):
    """{word: colour number below `count`} for lists of shared words shown together. A word
    has one colour in all of them, and words of one list differ where `count` allows."""
    colors = {}
    for word in dict.fromkeys(word for card in cards for word in card):
        taken = [colors[other] for card in cards if word in card for other in card if other in colors]
        # The colour least used beside this word, then least used at all.
        used = list(colors.values())
        colors[word] = min(range(count), key=lambda color: (taken.count(color), used.count(color), color))
    return colors


def _passage(text):
    """`text` without case, accents or punctuation, to tell when two highlights are copies."""
    return " ".join(re.findall(r"\w+", fold_text(text)))


def with_shared_words(index, annotation_id, others):
    """(id, unusual words it shares with `annotation_id`, rarest first) for each of `others`,
    in their order, to style the words of highlights that were matched some other way."""
    own = words(index.text_of.get(annotation_id))
    for other in others:
        common = [word for word in own if other in index.postings.get(word, ())]
        common.sort(key=lambda word: (-index.weights[word], word))
        yield other, [own[word] for word in common]


def build_index(highlights):
    """An index of (id, book_id, text) rows, for rank()."""
    book_of, text_of, length_of, passage_of, holders = {}, {}, {}, {}, {}
    for annotation_id, book_id, text in highlights:
        if annotation_id in book_of:  # Another user's copy of the same highlight.
            continue
        found = words(text)
        book_of[annotation_id] = book_id
        text_of[annotation_id] = text
        length_of[annotation_id] = len(found)
        passage_of[annotation_id] = hash(_passage(text))
        for word in found:
            holders.setdefault(word, []).append(annotation_id)

    cap = max(MIN_CAP, int(len(book_of) * MAX_SHARE))
    # Only words that could link two highlights.
    postings = {word: tuple(ids) for word, ids in holders.items() if 1 < len(ids) <= cap}
    weights = {word: math.log(len(book_of) / len(ids)) for word, ids in postings.items()}
    return Index(book_of, text_of, length_of, passage_of, postings, weights)


def rank(index, annotation_id):
    """[(id, shared words as `annotation_id` writes them)] for every related highlight from
    another book, the most related first."""
    own = words(index.text_of.get(annotation_id))
    shared = {}
    for word in own:
        for other in index.postings.get(word, ()):
            if index.book_of[other] != index.book_of[annotation_id]:
                shared.setdefault(other, []).append(word)

    scored = []
    for other, common in shared.items():
        # The same passage saved twice is nothing to discover.
        if len(common) < MIN_SHARED or index.passage_of[other] == index.passage_of[annotation_id]:
            continue
        # Rarer words count for more. A long passage shares words by chance, so divide
        # by the root of its length.
        score = sum(index.weights[word] for word in common) / math.sqrt(index.length_of[other])
        common.sort(key=lambda word: (-index.weights[word], word))
        scored.append((-score, other, [own[word] for word in common]))

    return [(other, common) for _, other, common in sorted(scored)]
