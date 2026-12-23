# SpendSense

SpendSense is a Streamlit app for importing expense claims, exploring spending, and reviewing policy violations. The five pages share a local SQLite database. Pandas calculates totals and checks claims against the spending limits in [expense_policy.csv](data/expense_policy.csv).

## Install and run

Use Git and Python 3.12. From a terminal, clone the repository and create a virtual environment.

```sh
git clone https://github.com/Vinilnaik3705/SpendSense.git
cd SpendSense
python -m venv .venv
```

Activate the environment with `.\.venv\Scripts\Activate.ps1` in Windows PowerShell or `source .venv/bin/activate` on macOS and Linux. Run these commands from the repository root. The dashboard needs Plotly in addition to the packages in `requirements.txt`.

```sh
python -m pip install -r requirements.txt "plotly>=5.22"
python -m streamlit run app.py
```

Open the local URL printed by Streamlit, usually [localhost:8501](http://localhost:8501). Choose **Upload & Overview** and click **Load Sample Data**, or upload a CSV matching [the sample claims](data/expense_claims.csv). The app creates `spendsense.db` in the working directory. Reimporting an existing claim ID preserves its saved review.

## Team

| Member | GitHub username | Module owned |
| --- | --- | --- |
| Abhash Singh | [@lostParsley](https://github.com/lostParsley) | Upload & Overview, AI categorisation and shared SQLite storage |
| Shubham Kumar | [@Cybersauraus](https://github.com/Cybersauraus) | Spend Dashboard |
| Khushi | [@khushi44998-cmd](https://github.com/khushi44998-cmd) | Claims Explorer |
| Vinil Naik | [@Vinilnaik3705](https://github.com/Vinilnaik3705) | Policy Review |
| Pranav Vishal | [@pranavnitjsr23](https://github.com/pranavnitjsr23) | Ask SpendSense |

## LLM provider and model

AI category suggestions and Ask SpendSense use the OpenAI Python SDK with a configurable provider. For a Groq setup, copy [.env.example](.env.example) to `.env` in the repository root, fill in the following values, and restart Streamlit. Keep your API key private.

```dotenv
LLM_API_KEY=your_groq_api_key
LLM_BASE_URL=https://api.groq.com/openai/v1
LLM_MODEL=openai/gpt-oss-20b
```

Ask SpendSense tries the shared configuration first. Optional fallback settings are `GEMINI_API_KEY` with `GEMINI_MODEL` (default `gemini-2.0-flash`) and `GROQ_API_KEY` with `GROQ_MODEL` (default `openai/gpt-oss-20b`). The upload, dashboard, explorer and policy checks work without an API key.

## Implementation status

| Module | Implemented |
| --- | --- |
| Upload & Overview | CSV validation, sample data loading, duplicate-safe imports, summary metrics and reviewer confirmation of AI category suggestions |
| Spend Dashboard | Department and month filters, spending totals, charts and top employees |
| Claims Explorer | Search, filters, claim details, policy reasons and saved review status |
| Policy Review | Category limits, nightly hotel limits, duplicate detection, high-value checks, multiple flags and approval or rejection with a required comment and timestamp |
| Ask SpendSense | Chat history, validated query plans, pandas calculations and AI-generated explanations |

### Remaining work and limitations

- Upload validates policy CSVs. To change the active limits, edit `data/expense_policy.csv` and refresh Policy Review.
- Add Plotly to the root dependency list. The installation command above includes it explicitly.
- Verify live category suggestions, provider fallback and chat answers with configured API keys. Cross-check the October meals question against the dashboard.

## Verify the installation

Run the tests and the independent sample-data check from the repository root.

```sh
python -m pytest -q
python scripts/check_ground_truth.py
```

On a fresh database, the supplied CSV contains 156 claims, including 8 with blank categories and 4 duplicates. Before any category changes, Policy Review lists 16 flagged claims. To check persistence, review a flagged sample claim, enter a comment, save the decision and refresh Claims Explorer.
