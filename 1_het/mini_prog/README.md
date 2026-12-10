# CodeMind

Kódbázis-elemző asszisztens, amely GitHub-repositorykat indexel, és természetes nyelvű kérdésekre
forráshivatkozásokkal alátámasztott választ ad. A rendszer több visszakeresési stratégiát valósít meg
(vektoros, hibrid, szelektív, ágensalapú és adaptív RAG), és ezek kiértékelésére saját mérőcsomagot tartalmaz.

## Komponensek

| Mappa | Szerep | Technológia |
|---|---|---|
| `ui/test` | Webes felület | Preact, Vite, MUI |
| `RagApi` | Backend: felhasználók, projektek, repository-import, beszélgetések, kódmetrikák | ASP.NET Core (.NET 9), EF Core, SQL Server |
| `AI` | Indexelés, visszakeresés, válaszgenerálás, ágensek | Python 3.11, FastAPI, LangGraph |
| `AI/codemind_eval` | A visszakeresési stratégiák kiértékelése | Python |
| `docs` | Részletes leírások és UML-diagramok | Markdown, PlantUML |

Külső szolgáltatások: Qdrant (vektoradatbázis), Neo4j (kódgráf), SQL Server (relációs adatok),
MinIO (fájltár), Ollama vagy OpenAI-kompatibilis LLM-szerver.

## Futtatás Docker Compose-zal

### Előfeltételek

- Docker Desktop (vagy Docker Engine Compose-zal)
- [Ollama](https://ollama.com) a gazdagépen, letöltött modellekkel:

  ```
  ollama pull llama3
  ollama pull embeddinggemma
  ```

### Indítás

```
docker compose up -d --build
```

Konfiguráció nélkül a rendszer teljesen lokálisan fut, a gazdagépen futó Ollamát használja.
Más modell vagy szolgáltató (Ollama Cloud, OpenAI-kompatibilis szerver) beállításához másold a
`.env.example` fájlt `.env` néven a `docker-compose.yml` mellé, és töltsd ki a szükséges értékeket.
A `.env` nincs verziókövetve.

GitHub-repositoryk importálásához ajánlott egy `GITHUB_TOKEN` megadása is a `.env` fájlban
a GitHub API korlátai miatt.

### Elérhetőségek

| Szolgáltatás | Cím |
|---|---|
| Webes felület | http://localhost:3000 |
| Backend API (Swagger) | http://localhost:5000/swagger |
| AI szolgáltatás (FastAPI docs) | http://localhost:8000/docs |
| Neo4j böngésző | http://localhost:7474 |
| MinIO konzol | http://localhost:9001 |
| Qdrant | http://localhost:6333/dashboard |

Az adatbázis-migrációk a backend indulásakor automatikusan lefutnak.

### Használat

1. Regisztrálj, majd jelentkezz be a webes felületen.
2. Hozz létre egy investigationt, azon belül egy projektet.
3. Adj hozzá egy GitHub-repositoryt (tulajdonos, név és opcionálisan commit vagy branch).
4. Az indexelés befejezése után tegyél fel kérdéseket a chatben. A válaszok mellett megjelennek
   a felhasznált bizonyítékok (kódrészletek, gráfkapcsolatok).

## Tesztek

```
cd AI
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python -m pytest
```

```
dotnet test RagApi/RagApi.csproj
```

```
cd ui/test
npm install
npx vitest run
```

A tesztek külső szolgáltatások (adatbázisok, LLM) nélkül futnak.

## Kiértékelés

A visszakeresési stratégiák összehasonlítása a `codemind_eval` csomaggal történik
(`python -m codemind_eval run | judge | score | report ...`). A benchmarkok az
`AI/eval/benchmarks` mappában vannak (Apache Ant, Bottle, JUnit 4). A teljes folyamat
leírása: [docs/evaluation.md](docs/evaluation.md).

## További dokumentáció

- [docs/agentic-retrieval.md](docs/agentic-retrieval.md): az ágensalapú visszakeresés működése
- [docs/code-metrics.md](docs/code-metrics.md): kódmetrikák
- [docs/design-pattern-analysis.md](docs/design-pattern-analysis.md): tervezési minták felismerése
- [docs/evaluation.md](docs/evaluation.md): kiértékelés
- [docs/uml](docs/uml): PlantUML-diagramok

## Megjegyzés a konfigurációról

Az `appsettings.json` és a `docker-compose.yml` fejlesztői alapértelmezett jelszavakat tartalmaz
(SQL Server, MinIO, belső API-kulcs), hogy a rendszer konfiguráció nélkül elinduljon. Éles
környezetben ezeket környezeti változókból vagy titokkezelőből kell megadni.
