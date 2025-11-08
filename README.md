# recommender-example-woocommerce

This repository contains an example Jupyter notebook (`recommender.ipynb`) implementing recommender-system experiments built for a **WordPress / WooCommerce** site. The notebook demonstrates multiple recommendation approaches (collaborative filtering, content-based methods, hybrid models, and ML-based ranking), data handling, and simple evaluation and visualization steps.

---

## Approaches implemented (high-level)
- Classical collaborative filtering using the `surprise` library (SVD, KNN, data loading via Dataset.load_from_df).
- Hybrid matrix factorization using LightFM (combines collaborative and content features).
- Content-based approaches using TF-IDF / count vectorizers and cosine similarity on item features/text.
- Neural (PyTorch) based models or embeddings for items/users (deep learning approaches).
- Feature-based / supervised ranking approaches using ML libraries (mlxtend, xgboost, lightgbm).
- Sequential / session-based recommendation approaches (if present).
- Persian text processing (Hazm) for cleaning/feature engineering of product titles/descriptions.

---

## Structure
```
/ (repo root)
├─ recommender.ipynb       # main notebook with experiments and visualizations
├─ db/                     # queries and connection 
├─ requirements.txt
└─ README.md
```
