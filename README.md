# RenkoPulse Android app

RenkoPulse is a Capacitor Android app for viewing the NSE/BSE Renko scanner's `signals.json` output. The APK is built as a debug APK and can be installed directly on an Android phone.

## Scanner data

The included `scanner.py` generates `docs/signals.json` and keeps its rolling market history in `data/history.parquet`. Install `requirements.txt` in Python 3.12+ and run `python scanner.py --mode bootstrap` for the initial history load, then `python scanner.py` for daily updates. The first bootstrap can take a while and depends on NSE/BSE and Yahoo Finance availability.

The `Daily NSE+BSE RenkoPulse scan` GitHub Action supports manual bootstrap and daily runs. On the first setup, push the project to a GitHub repository, run that action once with **bootstrap**, and then enable GitHub Actions. It fetches the latest published NSE and BSE daily bhavcopy after market close (scheduled every day at 20:00 IST), refreshes both exchanges' active equity lists, updates rolling history, and commits the scan feed. The Android app refreshes the feed at launch, when resumed, and every 30 minutes while open. This is end-of-day data, not intraday real-time quotes. The Android build action embeds that repository's raw `docs/signals.json` URL and publishes an APK artifact. Workflow runs may take a while during the initial bootstrap.

The scanner evaluates equities represented in recent NSE/BSE bhavcopy history. It keeps NSE as the primary listing for dual-listed ISINs and includes BSE-only equities. A signal requires at least 40 daily closes and 45 Renko bricks; shorter histories are counted as skipped, and stocks without a qualifying setup are not shown as calls.

When a stock qualifies as a two-of-three **BUY SETUP** and its latest daily close is above the four-stage Laguerre moving average (gamma 0.75), it is labeled **SUPER STRENGTH BUY SETUP**. This is a separate buy-setup category and is calculated from daily closes.

Signal cards can be sorted by market capitalization (low-to-high or high-to-low) or grouped alphabetically by sector. The daily feed enriches NSE calls from official quote/listing data, BSE-only calls from the official BSE listing when available, and fills missing metadata from Screener.in. Missing market caps sort last; metadata coverage is shown with the scan status.

## Build the Android APK

For the standard Capacitor build, install Node.js 20+, Java 21, and Android SDK platform 37/build tools. Then run:

```sh
npm install
npx cap add android
npx cap sync android
cd android
./gradlew assembleDebug
```

The APK is written to `android/app/build/outputs/apk/debug/app-debug.apk`. On a phone, transfer and open the APK, allowing installation from that source when Android prompts. The debug build is for direct installation/testing, not Play Store distribution.

This workspace also includes an APK packaging script for systems with `aapt`, `smali`, `zipalign`, `apksigner`, `keytool`, and an Android SDK platform installed:

```sh
npm run apk:build
```

It creates `dist/RenkoPulse.apk`, a directly installable debug APK using the same web assets and package ID. The packaged WebView app supports Android 8.0 and later and targets Android 16. Do not delete the generated debug keystore if you need to upgrade that same APK on a phone.

## Connect scan data

Open **Settings** in the app and enter a public HTTP(S) URL for the scanner's `signals.json`. A GitHub raw URL works, for example:

```text
https://raw.githubusercontent.com/USER/REPO/main/docs/signals.json
```

The feed must contain a `signals` array and may include `stats`, `trade_date`, and `source` fields. The app caches the last valid response for offline viewing. No market values are fabricated; the bundled `www/signals.json` is an empty initial state.

If you use the scanner notebook instead of a hosted feed, download its `signals.json` on your phone, then open **Settings → Load local signals.json** and select the downloaded file. The imported scan is saved on the phone and remains available offline.
