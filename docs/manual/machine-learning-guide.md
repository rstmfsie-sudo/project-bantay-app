# Machine learning

## The one fact that governs this whole page

**There are no human labels in this project.** As of 2026-11-30 the store holds 6544 detections and 220
alerts, and **0 labelled objects, 0 field observations and 0 movement labels**.

Every model here is therefore trained on **digital-twin simulated data**, and none of their scores is a
real-world figure. The app labels twin-trained results *ML (digital twin)* and will not call them anything
else.

**Hardware → dataset inspection** (or `/api/dataset/inspection`) counts this live rather than asserting it,
and tells you what would change it.

## The three models

| Model | Does | Trained on |
|---|---|---|
| Random Forest (`classifier.joblib`) | object class from cluster shape | digital twin |
| PointNet-style network (`pointnet.pt`) | object class from the point cloud | digital twin |
| Movement GRU (`motionnet.pt`) | movement state from a track's history | digital twin |

The default classifier is the **shape rules**, which are deterministic and need no training.

## The movement model does not beat the simple method

Measured on held-out simulated objects:

| | GRU | Non-ML baseline |
|---|---|---|
| Accuracy | ≈ 81 % | ≈ 99 % |
| Recall on approaching | lower | higher |

The baseline is a finite-difference velocity plus the app's own naming rule — what the app already does. So
the model ships **off**, the app says so on its own page, and it recommends against turning it on.

On this simulated task the label is itself a rule applied to the simulator's true velocity, which a filter
recovers almost exactly. A learned model can only show its worth on real measurements with real labels.

## Where a model is allowed to act

When the movement model is switched on, it may **only** fill in a movement state that the deterministic
estimator has already reported as UNCERTAIN, and only in the risk and context output.

It cannot change a measured distance, a measured level, an audible warning or a CRITICAL alert. Tests assert
that no confident wrong prediction can lower any level.

If a model is missing, incompatible or fails to load, the app carries on: sensors, proximity monitoring,
deterministic warnings and CRITICAL logic are untouched.

## UNKNOWN is a real answer

Every model is allowed to say "not enough evidence", and the app shows that rather than forcing a guess. A
confidence below the configured minimum becomes `unknown`.

## Model versioning

Each saved model carries a schema version, its feature list, its label map, its training configuration, its
evaluation results, its inference latency, its size and a checksum. A model that is incompatible or has been
altered is **refused, not loaded**. Statuses: NOT_TRAINED, TRAINING, TRAINED, VALIDATED, EXPERIMENTAL,
INCOMPATIBLE, UNAVAILABLE.

## Training on the twin, honestly

Training data is split **by simulated object**, so no frame of one object appears in two subsets. Labels come
from the simulator's true velocity; the model only ever sees noisy measurements. Reported metrics include
accuracy, precision, recall, F1, a confusion matrix, per-class results, false positives and negatives,
inference latency and model size — with particular attention to **false negatives on approaching objects**,
which are the dangerous kind of mistake.

## How to make any of this mean something

1. **Label real objects.** Dataset Manager, or the Follow control on a tracked object.
2. **Record real movement** in the field observations store, which keeps what you saw separate from what a
   model guessed.
3. **Calibrate**, so the distances the labels sit on are themselves checked.
4. Then train on "Both" and compare. The score on real objects is the only one worth quoting.

Until then, no amount of further modelling changes the answer.
