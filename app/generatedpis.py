import hashlib
import json
import os
import shutil
from collections import defaultdict
from PIL import Image
from tqdm import tqdm

# Pfad zu deinem res-Ordner
RES_DIR = "src/play/res"
NODPI_DIR = os.path.join("src/foss/res", "drawable-nodpi")
TARGET_NODPI_DIR = os.path.join(RES_DIR, "drawable-nodpi")
HASH_MANIFEST_PATH = os.path.join(".", ".icon_hashes.json")

# Feste Standard-Icon-Größen in Pixeln (Breite x Höhe)
ICON_SIZES = {
    "drawable-mdpi": (48, 48),
    "drawable-hdpi": (72, 72),
    "drawable-xhdpi": (96, 96),
    "drawable-xxhdpi": (144, 144),
    "drawable-xxxhdpi": (192, 192),
}


def compute_sha256(file_path):
    """Berechnet den SHA-256-Hash einer Datei."""
    hasher = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            hasher.update(chunk)
    return hasher.hexdigest()


def load_hash_manifest(manifest_path):
    """Lädt das gespeicherte Hash-Manifest, falls vorhanden."""
    if not os.path.exists(manifest_path):
        return {}
    try:
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
            return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_hash_manifest(manifest_path, manifest):
    """Speichert das Hash-Manifest atomar auf die Festplatte."""
    temp_path = f"{manifest_path}.tmp"
    with open(temp_path, "w", encoding="utf-8") as f:
        json.dump(manifest, f, indent=2, sort_keys=True)
    os.replace(temp_path, manifest_path)


def output_exists_for_entry(filename, entry):
    """Prüft, ob die erwarteten Zieldateien für einen Manifest-Eintrag vorhanden sind."""
    target_mode = entry.get("target")
    if target_mode == "nodpi":
        return os.path.exists(os.path.join(TARGET_NODPI_DIR, filename))
    if target_mode == "dpi":
        return all(
            os.path.exists(os.path.join(RES_DIR, folder_name, filename))
            for folder_name in ICON_SIZES.keys()
        )
    return False


def remove_existing_outputs(filename):
    """Entfernt vorhandene Ausgabedateien eines Icons vor einer Neuberechnung."""
    nodpi_file = os.path.join(TARGET_NODPI_DIR, filename)
    if os.path.exists(nodpi_file):
        os.remove(nodpi_file)

    for folder_name in ICON_SIZES.keys():
        dpi_file = os.path.join(RES_DIR, folder_name, filename)
        if os.path.exists(dpi_file):
            os.remove(dpi_file)


def count_webp_files(folder_path):
    """Zählt alle .webp Dateien in einem Ordner."""
    if not os.path.exists(folder_path):
        return 0
    return len([f for f in os.listdir(folder_path) if f.lower().endswith(".webp")])


def process_single_icon(file_path, output_path, size):
    """Skaliert ein Icon auf 90% Qualität, erzwingt 1-Bit Alpha und leert RGB-Daten bei A=0."""
    with Image.open(file_path) as img:
        img = img.convert("RGBA")

        # Bild skalieren
        resized_img = img.resize(size, Image.Resampling.LANCZOS)

        # Mit 90% Bildqualität speichern
        resized_img.save(output_path, "WEBP", quality=90, alpha=0)


def generate_webp_icons():
    if not os.path.exists(NODPI_DIR):
        print(f"Fehler: Ordner '{NODPI_DIR}' existiert nicht.")
        return

    # Zielordner erstellen
    for folder_name in ICON_SIZES.keys():
        os.makedirs(os.path.join(RES_DIR, folder_name), exist_ok=True)
    os.makedirs(TARGET_NODPI_DIR, exist_ok=True)

    # Nur WebP-Dateien einlesen
    source_files = sorted(
        [f for f in os.listdir(NODPI_DIR) if f.lower().endswith(".webp")]
    )
    expected_count = len(source_files)

    if expected_count == 0:
        print(f"Keine .webp-Dateien in '{NODPI_DIR}' gefunden.")
        return

    hash_manifest = load_hash_manifest(HASH_MANIFEST_PATH)
    errors = []
    fallback_copies_per_folder = defaultdict(int)
    nodpi_redirects_count = 0
    skipped_unchanged_count = 0
    updated_count = 0

    print(f"Verarbeite {expected_count} WebP-Icons...\n")
    for filename in tqdm(source_files, desc="Skaliere Icons", unit="icon"):
        file_path = os.path.join(NODPI_DIR, filename)
        original_size_bytes = os.path.getsize(file_path)
        temp_mdpi_path = os.path.join(RES_DIR, "drawable-mdpi", f"temp_{filename}")

        try:
            current_hash = compute_sha256(file_path)
            previous_entry = hash_manifest.get(filename)

            # Hash unverändert und Ziel-Icons bereits vorhanden -> überspringen
            if (
                isinstance(previous_entry, dict)
                and previous_entry.get("sha256") == current_hash
                and output_exists_for_entry(filename, previous_entry)
            ):
                skipped_unchanged_count += 1
                continue

            # Bei geändertem Hash oder fehlenden Ausgabedateien sauber neu aufbauen
            remove_existing_outputs(filename)

            # Test-Skalierung für die kleinste Dichte (mdpi)
            process_single_icon(file_path, temp_mdpi_path, ICON_SIZES["drawable-mdpi"])
            mdpi_scaled_size = os.path.getsize(temp_mdpi_path)

            # Aufräumen der temporären Test-Datei
            if os.path.exists(temp_mdpi_path):
                os.remove(temp_mdpi_path)

            # Wenn selbst das mdpi-Icon größer als das Original ist -> kopieren nach target drawable-nodpi
            if mdpi_scaled_size >= original_size_bytes:
                target_nodpi_path = os.path.join(TARGET_NODPI_DIR, filename)
                shutil.copy2(file_path, target_nodpi_path)
                hash_manifest[filename] = {
                    "sha256": current_hash,
                    "target": "nodpi",
                }
                updated_count += 1
                print(
                    f"\n⚠️  [nodpi]: '{filename}' ist auf mdpi größer ({mdpi_scaled_size} B) "
                    f"als das Original ({original_size_bytes} B). Kopiere direkt nach {TARGET_NODPI_DIR}."
                )
                nodpi_redirects_count += 1
                continue

            # Regulärer Ablauf für die übrigen DPI-Ordner
            for folder_name, size in ICON_SIZES.items():
                target_dir = os.path.join(RES_DIR, folder_name)
                output_path = os.path.join(target_dir, filename)

                process_single_icon(file_path, output_path, size)
                scaled_size_bytes = os.path.getsize(output_path)

                # Prüfen, ob das skalierte Bild größer als das Original ist
                if scaled_size_bytes >= original_size_bytes:
                    print(
                        f"\n⚠️  [{folder_name}]: Skaliertes Bild '{filename}' ({scaled_size_bytes} B) "
                        f"ist größer als Original ({original_size_bytes} B). Kopiere Originalbild."
                    )
                    shutil.copy2(file_path, output_path)
                    fallback_copies_per_folder[folder_name] += 1

            hash_manifest[filename] = {
                "sha256": current_hash,
                "target": "dpi",
            }
            updated_count += 1

        except Exception as e:
            if os.path.exists(temp_mdpi_path):
                os.remove(temp_mdpi_path)
            errors.append((filename, str(e)))

    save_hash_manifest(HASH_MANIFEST_PATH, hash_manifest)

    # Eventuell aufgetretene Einzelfehler ausgeben
    if errors:
        print("\nFolgende Dateien konnten nicht verarbeitet werden:")
        for fn, err in errors:
            print(f"  ❌ {fn}: {err}")

    # Zusammenfassung anzeigen
    print("\n--- Überprüfe Dateianzahlen & Statistik ---")
    print(f"ℹ️ Unverändert übersprungen: {skipped_unchanged_count} Dateien.")
    print(f"ℹ️ Neu skaliert/aktualisiert: {updated_count} Dateien.")

    for folder_name in ICON_SIZES.keys():
        target_dir = os.path.join(RES_DIR, folder_name)
        file_count = count_webp_files(target_dir)
        print(f"ℹ️ '{folder_name}': {file_count} Dateien.")

    target_nodpi_count = count_webp_files(TARGET_NODPI_DIR)
    print(f"ℹ️ 'drawable-nodpi' (Ziel): {target_nodpi_count} Dateien.")

    total_fallbacks = sum(fallback_copies_per_folder.values())
    print("\n----------------------------------")
    print(f"  Unskalierte Fallback-Kopien gesamt: {total_fallbacks}")
    for folder_name in ICON_SIZES.keys():
        count = fallback_copies_per_folder[folder_name]
        print(f"    - {folder_name}: {count}")
    print(f"  Direkt nach 'drawable-nodpi' kopierte Icons: {nodpi_redirects_count}")
    print("----------------------------------")


if __name__ == "__main__":
    generate_webp_icons()