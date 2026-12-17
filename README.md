# Remmi - Food Recommendation App

Remmi helps students track kitchen ingredients, see what's expiring, and find recipes that use what they already have.

You scan a grocery receipt or take a photo of your fridge. Remmi reads the items, you check and correct them, and they go into your kitchen with an estimated expiry date. Remmi then ranks recipes by what you have, how much of it you have, what expires soonest, and your preferences.

## What's in the app

| Tab | What it does |
| --- | --- |
| **Kitchen** | Items by Fridge / Pantry / Freezer with days left. Tap an item to edit its name, amount, storage or expiry. Swipe to delete (with undo). **Scan groceries** (receipt or fridge photo) or **Add item** by hand. |
| **Home** | Kitchen summary, what's expiring, and the top recipe matches that use what you have |
| **Recipes** | 484 recipes ranked for your kitchen, with search and filters (time, difficulty, budget, dietary). Each recipe shows which ingredients you have, don't have enough of, or are missing. You can add missing ones to the grocery list, rate and vote on recipes, and mark a recipe as cooked, which subtracts the amounts used from your kitchen. |
| **Grocery** | Shopping list: add, check off, delete, clear completed |
| **Profile** | Account and preferences (dietary restrictions, cooking ability, budget, time available, fitness goal). Share your own recipe. |

You can use the app as a guest (local data) or sign in to an account on the Remmi server, which then stores your kitchen and grocery list.

## How it works

| Part | Runs on | What it does |
| --- | --- | --- |
| **Receipt scanning** | Server | A receipt pipeline built around the pretrained EasyOCR models (CRAFT detector, `english_g2` recognizer). It uses tuned detection settings, a second pass that splits price columns EasyOCR merged into one box, physical row reconstruction, and a contextual parser that reads items, quantities and prices. The parser checks the arithmetic and flags anything uncertain for review. See [`backend/ocr/HANDOFF.md`](backend/ocr/HANDOFF.md). |
| **Fridge photos** | Server | Pretrained YOLO11n (COCO) object detection. It recognizes 10 foods (banana, apple, orange, broccoli, carrot, sandwich, hot dog, pizza, donut, cake) and counts them. See [`backend/services/yolo_service.py`](backend/services/yolo_service.py). |
| **Review before import** | iPhone | Every scanned item is shown for checking and editing before it's added. Uncertain receipt lines and low-confidence detections are marked. |
| **Ingredient matching** | iPhone and server | Parses amounts and units, and matches kitchen items to recipe lines as an exact match, a variant ("Cheddar" for "cheese") or a substitute ("lemon" for "lemon juice"). Each line is marked enough, not enough or missing, with unit conversion and no amount counted twice. Both read the same rules file, [`data/ingredient-rules/ingredient-rules.json`](data/ingredient-rules/ingredient-rules.json). See [`ios/Remmi/Services/IngredientMatcher.swift`](ios/Remmi/Services/IngredientMatcher.swift), [`backend/services/ingredient_matcher.py`](backend/services/ingredient_matcher.py) and [`RecipeAvailability.swift`](ios/Remmi/Services/RecipeAvailability.swift). |
| **Recipe recommendations** | iPhone | Weighted score: TF-IDF ingredient similarity blended with quantity-aware availability (0.30), expiration urgency (0.25), preference fit (0.20), cooking time (0.08), difficulty (0.08) and community votes (0.09). Dietary restrictions are hard constraints. See [`ios/Remmi/Services/RecommendationEngine.swift`](ios/Remmi/Services/RecommendationEngine.swift). |
| **Server recommendations** | Server | The same weighted content model plus user-based collaborative filtering from recipe ratings (0.6 content + 0.4 collaborative), falling back to content only for users without ratings. Served at `GET /recommendations`. **The app currently shows the on-device ranking, not this one.** See [`backend/services/recommendation_service.py`](backend/services/recommendation_service.py). |
| **Accounts and data** | Server | FastAPI + SQLite: accounts (JWT), kitchen items, grocery list, recipes, ratings and votes |

### Recipe catalog

- **471 recipes from [TheMealDB](https://www.themealdb.com/)**, selected reproducibly from a recorded API snapshot, plus **13 sample recipes**.
- The app and the server use byte-identical copies of the catalog.
- TheMealDB gives no cooking time, difficulty or price, and none is invented. Those factors score neutrally for catalog recipes, and specific time filters leave them out.
- Recipe photos load from TheMealDB and are cached for offline use.
- See [`data/recipe-catalog/themealdb/README.md`](data/recipe-catalog/themealdb/README.md).

## Repository layout

| Path | Contents |
| --- | --- |
| `ios/` | Native iPhone app (SwiftUI) |
| `ios/LogicTests/` | Swift package that tests the app's logic (matching, availability, ranking, catalog, scan results) without Xcode's simulator |
| `backend/` | Python backend: API server, OCR pipeline, YOLO service, recommender, database. Setup in [`backend/README.md`](backend/README.md). |
| `backend/ocr/` | Receipt OCR pipeline, dataset preparation, evaluation harness and experiment docs (`backend/ocr/docs/`) |
| `backend/api/` | The HTTP server the app talks to (`python -m api`) |
| `backend/evaluation/` | Evaluation scripts for OCR, YOLO and recommendations |
| `data/recipe-catalog/` | Recipe catalog snapshots and build notes |
| `tools/` | Scripts that fetch and build the recipe catalog |

### iOS code (`ios/Remmi/`)

| Folder | Contents |
| --- | --- |
| `App/` | App entry point and root layout |
| `Models/` | Data types, the bundled recipe catalog loader and the sample data |
| `State/` | `AppState`, the observable store holding all app state, recommendations and server sync |
| `Services/` | Recommendation engine, ingredient matching, server clients (`APIService`, `ReceiptScanAPI`, `FridgeScanAPI`), scanning, recipe photos |
| `Screens/` | Home, Kitchen, Recipes, Grocery, Profile, Login and the recipe page |
| `Sheets/` | Scan and review, add/edit item, preferences, recipe filters, share a recipe |
| `Components/`, `Theme/` | Reusable views, colours, typography |
| `Resources/` | `recipe-catalog.json`, sample recipe photos, fonts (SIL Open Font License) |

## Running the iOS app

### Requirements

- macOS with **Xcode 16 or later** (the project uses Xcode's synchronized folders)
- iOS 17+ simulator or device

If you only have the Command Line Tools installed, install Xcode from the Mac App Store, then:

```sh
sudo xcode-select -s /Applications/Xcode.app/Contents/Developer
sudo xcodebuild -license accept
xcodebuild -downloadPlatform iOS   # installs the iOS simulator runtime if missing
```

### In Xcode

1. Open `ios/Remmi.xcodeproj`.
2. Pick the **Remmi** scheme and an iPhone simulator (for example, iPhone 16).
3. Press **Run** (⌘R).

To run on a physical iPhone, select the **Remmi** target, go to **Signing & Capabilities**, choose your team, and change the bundle identifier if Xcode asks you to.

### From the command line

```sh
cd ios
xcodebuild -project Remmi.xcodeproj -scheme Remmi \
  -destination 'platform=iOS Simulator,name=iPhone 16' build
```

The app works without the server: guest mode, recipes and recommendations all run on the phone. Scanning receipts and fridge photos, and signing in, need the server.

## Running the server

Full setup is in [`backend/README.md`](backend/README.md). In short (Python 3.13, about 1.5 GB of disk space, run from `backend/`):

```sh
cd backend
python3.13 -m venv .venv && source .venv/bin/activate
pip install --upgrade pip
pip install -r ocr/requirements.txt -r api/requirements.txt
pip install --no-deps -r api/requirements-yolo.txt          # fridge detector
python -c "import easyocr; easyocr.Reader(['en'], gpu=False)"  # one-time OCR model download (~100 MB)
python -m api                                               # http://127.0.0.1:8000
```

- **Simulator:** the app uses `http://127.0.0.1:8000` by default.
- **Physical iPhone:** start the server with `python -m api --host 0.0.0.0`. Then, on the scan screen, long-press the "Scan your receipt" or "Scan your fridge" title and enter your Mac's local address (for example `http://192.168.1.20:8000`). The phone and the Mac must be on the same Wi-Fi.
- The YOLO weights (`yolo11n.pt`) download automatically on the first fridge scan.
- `GET /health` reports whether the models are loaded.

You can also scan a receipt from the command line: `python -m ocr.scan path/to/receipt.jpg`.

## Tests

```sh
cd backend && source .venv/bin/activate && pytest   # backend: OCR pipeline, datasets, API, catalog
cd ios/LogicTests && swift test                      # app logic: matching, availability, ranking, catalog
```

Tests that need the prepared OCR datasets or downloaded model weights are skipped until those exist. See [`backend/README.md`](backend/README.md) and [`backend/ocr/docs/datasets.md`](backend/ocr/docs/datasets.md).

## Evaluation

The receipt pipeline was developed against a frozen split of public receipt datasets (CORD, SROIE, UniqueData): 40 development receipts and 38 held-out test receipts. Each stage (detection settings, second pass, row reconstruction, parser) was compared with a baseline on the development receipts. The method and the development results are written up in [`backend/ocr/docs/`](backend/ocr/docs/). The 38 held-out test receipts were evaluated once at the end with the same contextual parser: item F1 rose from 89.4% to 94.9% on grocery receipts and fell from 88.9% to 81.4% on CORD. The output of that run is not in this repository.

Ingredient matching was tested on 320 TheMealDB meals that are not in the catalog (4,266 ingredient lines), labelled by hand without looking at the matcher's output: precision 93.7% and recall 92.4%, against 67.4% and 64.1% for the old matcher. The labels, the frozen rules and the result are in [`data/ingredient-rules/holdout/`](data/ingredient-rules/holdout/README.md).

The fridge detector (pretrained COCO YOLO11n) was tested on 400 COCO validation images, 300 with food and 100 without: precision 82.0%, recall 64.4% and F1 72.2% on the 10 foods it can recognize. These are not fridge photos, so accuracy on real fridges is unknown. The images, labels and output of that run are not in this repository.

Result files are written to `backend/ocr/results/`, which Git ignores. Re-run the experiments to reproduce them.

## Current limitations

- **Recommendations:** the app shows its own on-device ranking. The server's collaborative filtering is not used by the app yet.
- **Votes:** the vote counts shown on recipes are demonstration data. Votes and ratings you give are saved to the server but don't change the ranking in the app.
- **Fridge detection:** pretrained COCO YOLO recognizes only 10 foods, and its accuracy was measured on COCO images, not fridge photos (see Evaluation). The 81-class grocery model in `yolo_service.py` needs fine-tuned weights that are not included.
- **Ingredient matching:** the app and the server share one rules file ([`data/ingredient-rules/`](data/ingredient-rules/README.md)). It is rule-based, so ingredients the rules don't cover can be missed or matched wrongly (see the error list in `holdout/first-result.json`).
- **Dietary tags:** TheMealDB recipes are tagged only Vegetarian or Vegan, so filters such as Gluten-free, Dairy-free, No nuts or Halal leave out the catalog recipes.
- **Shared recipes:** recipes you share stay on your phone for the session. They are not uploaded or saved.
- **Expiry dates:** estimated from the item's name, and editable. They are not read from packaging.
- **Server:** runs on your own Mac over the local network. Receipt OCR takes about 10–15 s per photo on the CPU.

## Credits

Recipe data and photos: [TheMealDB](https://www.themealdb.com/). OCR: [EasyOCR](https://github.com/JaidedAI/EasyOCR). Object detection: [Ultralytics YOLO11](https://docs.ultralytics.com/). Receipt datasets: CORD v2, ICDAR 2019 SROIE and UniqueData; see [`backend/ocr/docs/datasets.md`](backend/ocr/docs/datasets.md) for their licences.
