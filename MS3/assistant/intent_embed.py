"""Embedding-similarity intent classifier.

1. Embed every example phrasing from data/intent_examples.json once.
   Names are masked first ("Leclerc" -> "the driver", "2022" -> "the year"):
   without that, questions sharing a driver name looked alike even when they
   asked different things (leave-one-out: 36/96 correct without masking).
2. Embed the message and compare it with every example (cosine similarity).
3. The score of an intent is its best-matching example.
4. If the best score is below MIN_SCORE, or the runner-up is within MARGIN,
   we do not guess: the answer is UNSURE and the app asks to rephrase.
5. Out-of-scope is never given on similarity alone: the out_of_scope_evidence
   rule must agree, otherwise the answer is UNSURE.

MIN_SCORE and MARGIN were chosen in notebooks/01_intent_eval.ipynb on the
example phrasings only (leave-one-out), never on the evaluation questions.
"""
import json
from functools import lru_cache

import numpy as np

from assistant.config import MS3_DIR
from assistant.entities import extract, mask, norm
from assistant.intents import FOLLOW_UP, UNSURE, is_follow_up, out_of_scope_evidence

MODEL_NAME = 'sentence-transformers/all-MiniLM-L6-v2'
EXAMPLES_FILE = MS3_DIR / 'data' / 'intent_examples.json'

MIN_SCORE = 0.70   # set from the leave-one-out study in the notebook (section 3)
MARGIN = 0.06


@lru_cache(maxsize=1)
def model():
    from sentence_transformers import SentenceTransformer   # slow import, so only when needed
    return SentenceTransformer(MODEL_NAME)


@lru_cache(maxsize=1)
def example_vectors():
    """(labels, vectors): one row per example phrasing, embedded once."""
    examples = json.load(open(EXAMPLES_FILE, encoding='utf-8'))
    labels = [label for label, sentences in examples.items() for _ in sentences]
    sentences = [mask(s) for sentences in examples.values() for s in sentences]
    return labels, model().encode(sentences, normalize_embeddings=True)


def embed(message):
    # names are masked first ("Leclerc" -> "the driver"), so similarity follows the question, not the names
    return model().encode([mask(message)], normalize_embeddings=True)[0]


def scores_by_intent(vector, labels, vectors):
    """Best cosine similarity per intent (vectors are normalised, so a dot product is the cosine)."""
    similarity = vectors @ vector
    best = {}
    for label, score in zip(labels, similarity):
        best[label] = max(best.get(label, -1.0), float(score))
    return sorted(best.items(), key=lambda item: item[1], reverse=True)


def decide(ranked, text, found, min_score=MIN_SCORE, margin=MARGIN):
    """Apply the minimum score, the margin and the out-of-scope rule to the ranked intents."""
    (top, best), (_, second) = ranked[0], ranked[1]
    if best < min_score or best - second < margin:
        # not confident; if there is no F1 content at all, a rule (not similarity) says out of scope
        if out_of_scope_evidence(text, found):
            return 'out_of_scope', 'low similarity and the out-of-scope rule agrees'
        return UNSURE, 'best %.2f, runner-up %.2f: too low or too close' % (best, second)
    if top == 'out_of_scope' and not out_of_scope_evidence(text, found):
        return UNSURE, 'nearest is out of scope, but the message has F1 content and no off-graph topic'
    return top, 'best %.2f, runner-up %.2f' % (best, second)


def classify(message):
    """Return {'label', 'reason', 'ranked'}; label is an intent, FOLLOW_UP or UNSURE."""
    text = norm(message)
    found = extract(message)
    if is_follow_up(text, found):
        return {'label': FOLLOW_UP, 'reason': 'short message that continues the last question', 'ranked': []}

    labels, vectors = example_vectors()
    ranked = scores_by_intent(embed(message), labels, vectors)
    label, reason = decide(ranked, text, found)
    return {'label': label, 'reason': reason, 'ranked': ranked[:3]}
