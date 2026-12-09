# Remmi - Food Recommendation App

Remmi helps students track kitchen ingredients, see what's expiring, and find recipes that use what they already have.

## Repository layout

| Path | Contents |
| --- | --- |
| `ios/` | Native iPhone app (SwiftUI). This is the frontend. |
| `backend/` | Python backend. Currently the OCR development environment only; setup in [`backend/README.md`](backend/README.md). |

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

### What to try

The app opens on **Kitchen**, as the prototype does. Everything runs on mock data held in memory, so it resets each time the app launches.

- **Kitchen:** filter by Fridge/Pantry/Freezer, tap an item to see freshness or remove it, **Scan groceries** (mock receipt/fridge results), **Add item**.
- **Home:** kitchen summary, edit tonight's check-in, open a recipe match, quick actions, community recipes.
- **Recipes:** search, the four filter sheets (dietary is multi-select with **Apply**), open a recipe, view instructions, add missing ingredients to the grocery list, mark as cooked.
- **Grocery:** add items, check them off, delete, clear completed.
- **Profile:** static account summary.

### Code structure (`ios/Remmi/`)

| Folder | Contents |
| --- | --- |
| `App/` | App entry point and root layout (`ContentView`) |
| `Models/` | Data types and `MockData` (the prototype's sample content) |
| `State/` | `AppState`, the single observable store holding all UI state and actions |
| `Theme/` | Colours, typography (CSS line-height and letter-spacing equivalents), shared modifiers |
| `Components/` | Reusable views: icons, headers, cards, rows, form controls, bottom nav, bottom sheet |
| `Screens/` | Home, Kitchen, Recipes, Grocery, Profile and the recipe page |
| `Sheets/` | Scan, add item, item detail and recipe filter sheets |
| `Resources/Fonts/` | DM Sans and Manrope variable fonts (SIL Open Font License) |

Backend features (OCR, image recognition, recommendations) are not implemented. `MockData.scanResults(for:)` and `MockData.recipes` are the placeholders to replace.
