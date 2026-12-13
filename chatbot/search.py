"""Search the user's expenses by meaning (Step 15).

Two backends behind one function, find_matches():

- "embeddings" (developer computer only): a local Hugging Face sentence
  model turns each distinct description into a vector, stored once per user
  in description_vectors, and NumPy compares them with the query.
- "like" (online and in tests): the query's words are matched against the
  descriptions with SQL LIKE in database/db.py.

SPENDLY_SEARCH_BACKEND picks one: blank or "auto" uses embeddings when the
packages are installed (or a test embedder is set), except with
SPENDLY_ENV=production, where it uses LIKE; "like" always uses LIKE;
"embeddings" insists on them and raises a clear error when they are not
installed. sentence_transformers and numpy are imported only on the
embeddings path, so the app and the tests run without them. An error while
embedding is logged (type only) and that search falls back to LIKE.

No SQL here: every read and write goes through database/db.py helpers,
which filter on user_id and on active (not soft-deleted) rows.
"""

import importlib.util
import logging
import os
import re
import threading

from database import db
from validation import normalize_description

logger = logging.getLogger(__name__)

EMBEDDING_MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
# Cosine similarity a description needs to count as a match. Tuned by hand
# with docs/search_eval.md.
MATCH_THRESHOLD = 0.5
# At most this many distinct descriptions are counted for one query.
TOP_K = 20
# At most EMBED_BATCH_MAX new descriptions are embedded per search, each cut
# to EMBED_TEXT_MAX characters, so one search never blocks for long; the rest
# are embedded by later searches.
EMBED_BATCH_MAX = 200
EMBED_TEXT_MAX = 200
# LIKE backend: words shorter than MIN_WORD are ignored; at most MAX_WORDS.
MIN_WORD = 3
MAX_WORDS = 10

# Filler words in questions (English and Hinglish) that never name a thing
# the user bought.
STOP_WORDS = frozenset("""
    how much many what was were did does have has had the and for with from
    into this that these those last next month months week weeks year years
    today yesterday all time total spent spend spending spends cost costs
    paid pay money rupees rupee rs inr expense expenses expenditure bought
    buy show list tell give find search about over under any some
    kitna kitne kitni kya hai hain tha the thi hua hui huye gaya gayi gaye
    kharch kharcha kharche mera mere meri maine humne apna par pe aur bhi
    wala wali wale isme iss uss abhi pichle pichla pichhle mahine mahina
    hafte saal liye kiya kiye
    """.split())

_embedder = None  # callable: list[str] -> 2-D array (one row per text)
_embedder_name = None
_load_lock = threading.Lock()  # one model load, even with parallel requests


def set_embedder(fn, name="custom"):
    """Use fn as the embedder; None resets it. Used by _get_embedder() and by
    the tests (a small fake embedder), never by request code."""
    global _embedder, _embedder_name
    _embedder = fn
    _embedder_name = name if fn is not None else None


def _packages_installed():
    return all(
        importlib.util.find_spec(name) is not None
        for name in ("numpy", "sentence_transformers")
    )


def backend():
    """ "embeddings" or "like", from SPENDLY_SEARCH_BACKEND (read every call)."""
    raw = os.environ.get("SPENDLY_SEARCH_BACKEND", "").strip().lower()
    if raw in ("like", "embeddings"):
        return raw
    if raw not in ("", "auto"):
        logger.warning("Unknown SPENDLY_SEARCH_BACKEND; using auto")
    # A web server never loads the local model unless asked to explicitly.
    if os.environ.get("SPENDLY_ENV", "").strip().lower() == "production":
        return "like"
    if _embedder is not None or _packages_installed():
        return "embeddings"
    return "like"


def model_name():
    """The name stored in description_vectors.model for the current embedder."""
    if _embedder is not None:
        return _embedder_name
    return os.environ.get("SPENDLY_EMBEDDING_MODEL", "").strip() or EMBEDDING_MODEL


def _hf_token():
    """HUGGINGFACE_KEY (or HF_TOKEN), used only to download the model from
    the Hugging Face Hub; None when unset. Never logged."""
    for name in ("HUGGINGFACE_KEY", "HF_TOKEN"):
        value = os.environ.get(name, "").strip()
        if value:
            return value
    return None


def _get_embedder():
    """The embedder, loading the local sentence model on first use.

    The model runs on this computer: descriptions are never sent to Hugging
    Face. The token only authenticates the one-time model download.
    """
    with _load_lock:
        if _embedder is None:
            from sentence_transformers import SentenceTransformer

            name = model_name()
            if name != EMBEDDING_MODEL:
                logger.warning("Using embedding model %s from "
                               "SPENDLY_EMBEDDING_MODEL", name)
            model = SentenceTransformer(name, token=_hf_token())
            set_embedder(
                lambda texts: model.encode(list(texts), convert_to_numpy=True),
                name=name,
            )
        return _embedder


def _unit_rows(matrix):
    """float32 rows scaled to length 1 (zero rows stay zero)."""
    import numpy as np

    matrix = np.asarray(matrix, dtype=np.float32)
    if matrix.ndim == 1:
        matrix = matrix.reshape(1, -1)
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return matrix / norms


def _from_bytes(raw):
    import numpy as np

    return np.frombuffer(raw, dtype=np.float32)


def sync_vectors(user_id):
    """{text_key: unit vector} for each active description of user_id.

    Embeds descriptions that have no vector yet (new, edited or restored
    ones) in one batch of at most EMBED_BATCH_MAX, and drops vectors of
    descriptions that are gone. Descriptions left over wait for the next
    search and are not matched until then.
    """
    import numpy as np

    name = model_name()
    active = db.get_active_descriptions(user_id)
    stored = {
        key: _from_bytes(raw) for key, raw in db.get_description_vectors(user_id, name)
    }
    missing = sorted(active - set(stored))[:EMBED_BATCH_MAX]
    if missing:
        vectors = _unit_rows(
            _get_embedder()([key[:EMBED_TEXT_MAX] for key in missing])
        )
        db.save_description_vectors(
            user_id,
            name,
            [
                (key, vec.astype(np.float32).tobytes())
                for key, vec in zip(missing, vectors)
            ],
        )
        stored.update(zip(missing, vectors))
    if set(stored) - active:
        db.prune_description_vectors(user_id)
    return {key: stored[key] for key in active if key in stored}


def _embedding_matches(user_id, query):
    """Description keys similar to query, most similar first (at most TOP_K)."""
    import numpy as np

    vectors = sync_vectors(user_id)
    if not vectors:
        return []
    keys = list(vectors)
    matrix = np.vstack([vectors[k] for k in keys])
    query_vec = _unit_rows(_get_embedder()([(query or "")[:EMBED_TEXT_MAX]]))[0]
    scores = matrix @ query_vec
    ranked = sorted(zip(scores.tolist(), keys), key=lambda p: (-p[0], p[1]))
    return [key for score, key in ranked if score >= MATCH_THRESHOLD][:TOP_K]


def words_for_like(query):
    """The query's content words for the LIKE backend: lower-case, letters
    only, no stop words or words shorter than MIN_WORD, at most MAX_WORDS."""
    words = []
    for word in re.findall(r"[^\W\d_]+", (query or "").lower()):
        if len(word) >= MIN_WORD and word not in STOP_WORDS and word not in words:
            words.append(word)
    return words[:MAX_WORDS]


def _distinct_keys(rows, order=None):
    """Normalised descriptions of rows, in order (or first appearance)."""
    present = dict.fromkeys(
        key for key in (normalize_description(r["description"]) for r in rows)
        if key
    )
    if order is None:
        return list(present)
    return [key for key in order if key in present]


def find_matches(user_id, query, start=None, end=None, category=None):
    """(counted_keys, rows, backend_used) for user_id's expenses matching query.

    rows are active expenses in the inclusive date range (and category, if
    given), newest first. counted_keys are the distinct descriptions those
    rows were counted under.
    """
    if backend() == "embeddings":
        if _embedder is None and not _packages_installed():
            # Only an explicit SPENDLY_SEARCH_BACKEND=embeddings gets here
            # ("auto" checks first): a setup mistake, so say so loudly.
            raise RuntimeError(
                "SPENDLY_SEARCH_BACKEND=embeddings, but numpy and "
                "sentence-transformers are not installed. Run "
                "pip install -r requirements-embeddings.txt or use 'like'."
            )
        try:
            ranked = _embedding_matches(user_id, query)
            rows = db.get_expenses_by_descriptions(
                user_id, ranked, start, end, category
            )
            return _distinct_keys(rows, order=ranked), rows, "embeddings"
        except Exception as exc:
            # The type only: an error message could quote description text.
            logger.warning(
                "Embedding search failed for user %s (%s); using LIKE",
                user_id,
                type(exc).__name__,
            )
    rows = db.search_descriptions_like(
        user_id, words_for_like(query), start, end, category
    )
    return _distinct_keys(rows), rows, "like"
