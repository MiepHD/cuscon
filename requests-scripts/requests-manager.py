#!/usr/bin/env python3
import json
import os
import re
import sys
import zipfile
import shutil
import tempfile
import subprocess
import requests
from msal import PublicClientApplication, SerializableTokenCache
from google.oauth2 import service_account
from googleapiclient.discovery import build

# ================= CONFIGURATION =================
MS_CLIENT_ID = "abe95a41-0f7d-43d6-926b-e4b27ceeda5a"
MS_TENANT = "froxot.de"
MS_SCOPES = ["https://graph.microsoft.com/Mail.ReadWrite"]

GOOGLE_JSON_PATH = "google_credentials.json"
PACKAGE_NAME = "com.froxot.cuscon"

CACHE_FILE = "tokens_cache.json"
DATABASE_FILE = "orders_db.json"
MSG_IDS_FILE = "msg_ids.json"
OUTPUT_DIR = "."

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
COMPARE_SCRIPT = os.path.join(SCRIPT_DIR, "compare_request_to_existing_icons.py")
# =================================================

os.makedirs(OUTPUT_DIR, exist_ok=True)

def load_json(filepath, default_value):
    if os.path.exists(filepath):
        try:
            with open(filepath, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[!] Fehler beim Laden von '{filepath}': {e}")
    return default_value

def save_json(filepath, data):
    with open(filepath, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=4)

def load_db():
    data = load_json(DATABASE_FILE, {"orders": {}})
    if "orders" not in data:
        data = {"orders": data}
    return data

def save_db(db):
    save_json(DATABASE_FILE, db)

def load_msg_ids():
    return load_json(MSG_IDS_FILE, {"processed_msg_ids": [], "ignored_msg_ids": []})

def save_msg_ids(msg_ids_data):
    save_json(MSG_IDS_FILE, msg_ids_data)

def get_ms_token():
    cache = SerializableTokenCache()
    if os.path.exists(CACHE_FILE):
        with open(CACHE_FILE, "r") as f:
            cache.deserialize(f.read())

    app = PublicClientApplication(
        MS_CLIENT_ID,
        authority=f"https://login.microsoftonline.com/{MS_TENANT}",
        token_cache=cache
    )
    
    accounts = app.get_accounts()
    if accounts:
        result = app.acquire_token_silent(MS_SCOPES, account=accounts[0])
        if result and "access_token" in result:
            return result['access_token']

    flow = app.initiate_device_flow(scopes=MS_SCOPES)
    if "user_code" not in flow:
        raise ValueError(f"Device Flow fehlgeschlagen: {flow.get('error_description')}")

    print("=" * 60)
    print(flow['message'])
    print("=" * 60)
    
    result = app.acquire_token_by_device_flow(flow)

    if "access_token" in result:
        if cache.has_state_changed:
            with open(CACHE_FILE, "w") as f:
                f.write(cache.serialize())
        return result['access_token']
    else:
        error_msg = result.get("error_description", "Unbekannter Fehler")
        raise RuntimeError(f"Microsoft Token konnte nicht abgerufen werden: {error_msg}")

def clean_html(html_content):
    text = re.sub(r'<[^>]+>', ' ', html_content)
    text = re.sub(r'&nbsp;', ' ', text)
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return "\n".join(lines)

def parse_email_body(body_text):
    order_id_match = re.search(r"Order\s*Id\s*:\s*([^\s\r\n<]+)", body_text, re.IGNORECASE)
    product_id_match = re.search(r"Product\s*Id\s*:\s*([^\s\r\n<]+)", body_text, re.IGNORECASE)
    
    order_id = order_id_match.group(1) if order_id_match else None
    product_id = product_id_match.group(1) if product_id_match else None
    
    return order_id, product_id


def count_icons_in_folder(folder_path):
    count = 0
    for root, _, files in os.walk(folder_path):
        for name in files:
            if name.lower().endswith(('.png', '.svg', '.jpg', '.webp')):
                count += 1
    return count


def zip_folder(source_dir, output_zip_path):
    with zipfile.ZipFile(output_zip_path, 'w', zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(source_dir):
            for file in files:
                abs_path = os.path.join(root, file)
                rel_path = os.path.relpath(abs_path, source_dir)
                zf.write(abs_path, rel_path)


def process_zip_with_compare_script(zip_path, output_zip_path):
    work_dir = tempfile.mkdtemp(prefix="order_zip_")
    extract_dir = os.path.join(work_dir, "extracted")
    os.makedirs(extract_dir, exist_ok=True)

    try:
        with zipfile.ZipFile(zip_path, 'r') as zf:
            zf.extractall(extract_dir)

        # Falls im ZIP nur ein einzelner Unterordner liegt, darin arbeiten; sonst direkt in extract_dir
        entries = [e for e in os.listdir(extract_dir) if not e.startswith("__MACOSX")]
        target_dir = extract_dir
        if len(entries) == 1 and os.path.isdir(os.path.join(extract_dir, entries[0])):
            target_dir = os.path.join(extract_dir, entries[0])

        print(f"[*] Führe '{COMPARE_SCRIPT}' in '{target_dir}' aus...")
        subprocess.run(
            [sys.executable, COMPARE_SCRIPT, "-rmaa"],
            cwd=target_dir,
            check=True
        )

        icon_count = count_icons_in_folder(target_dir)
        zip_folder(target_dir, output_zip_path)
        return icon_count
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def handle_interactive_decision(subject, preview_body, error_msg):
    print("\n" + "=" * 60)
    print(f"[PRÜFUNG FEHLGESCHLAGEN]: {error_msg}")
    print(f"BETREFF: {subject}")
    print("-" * 60)
    print("INHALT (Auszug):")
    print(preview_body[:400] + ("..." if len(preview_body) > 400 else ""))
    print("=" * 60)

    while True:
        choice = input("Wähle eine Aktion: [s]kip (Überspringen) / [m]anual (Order-ID händisch eingeben) / [i]gnore (Dauerhaft lokal ignorieren)? ").lower()
        if choice in ['s', 'skip']:
            return 'skip', None
        elif choice in ['m', 'manual']:
            manual_id = input("Bitte gib die Order-ID manuell ein: ").strip()
            return 'manual', manual_id
        elif choice in ['i', 'ignore']:
            return 'ignore', None

def main():
    token = get_ms_token()
    db = load_db()
    msg_db = load_msg_ids()

    headers = {'Authorization': f'Bearer {token}'}
    
    url = "https://graph.microsoft.com/v1.0/me/messages?$orderby=receivedDateTime desc&$top=50"
    response = requests.get(url, headers=headers).json()

    all_messages = response.get('value', [])
    
    messages = [
        m for m in all_messages
        if 'request' in m.get('subject', '').lower()
    ]

    print(f"Gefundene passende Anfragen (unter den letzten 50 Mails): {len(messages)}")

    for msg in messages:
        msg_id = msg['id']
        subject = msg.get('subject', 'Kein Betreff')
        
        if msg_id in msg_db.get("processed_msg_ids", []):
            continue
        if msg_id in msg_db.get("ignored_msg_ids", []):
            continue

        raw_body = msg.get('body', {}).get('content', '')
        clean_text = clean_html(raw_body)
        order_id, product_id = parse_email_body(clean_text)
        
        # 1. Order ID Prüfung
        if not order_id:
            action, manual_id = handle_interactive_decision(
                subject, clean_text, "Keine Order ID automatisch erkannt."
            )
            if action == 'skip':
                continue
            elif action == 'ignore':
                msg_db["ignored_msg_ids"].append(msg_id)
                save_msg_ids(msg_db)
                print(f"[!] Mail '{subject}' lokal als ignoriert gespeichert.")
                continue
            elif action == 'manual':
                order_id = manual_id

        # 3. Anhänge abrufen
        att_url = f"https://graph.microsoft.com/v1.0/me/messages/{msg_id}/attachments"
        attachments = requests.get(att_url, headers=headers).json().get('value', [])
        
        zip_attachment = None
        for att in attachments:
            if att.get('name', '').endswith('.zip'):
                zip_attachment = att
                break
                
        if not zip_attachment:
            action, _ = handle_interactive_decision(
                subject, clean_text, f"Keine ZIP-Datei in Mail mit Order ID {order_id} gefunden."
            )
            if action == 'skip':
                continue
            elif action == 'ignore':
                msg_db["ignored_msg_ids"].append(msg_id)
                save_msg_ids(msg_db)
                print(f"[!] Mail ohne ZIP (Order ID: {order_id}) lokal als ignoriert gespeichert.")
                continue

        if not zip_attachment or 'id' not in zip_attachment:
            print("[!] Warnung: Keine gültige ZIP-Datei vorhanden. Überspringe E-Mail.")
            continue

        # 4. ZIP-Inhalt herunterladen
        att_id = zip_attachment['id']
        download_url = f"https://graph.microsoft.com/v1.0/me/messages/{msg_id}/attachments/{att_id}/$value"
        res_download = requests.get(download_url, headers=headers)

        if res_download.status_code != 200:
            action, _ = handle_interactive_decision(
                subject, clean_text, f"Fehler beim Download des ZIP-Anhangs (Status-Code: {res_download.status_code})."
            )
            if action == 'skip':
                continue
            elif action == 'ignore':
                msg_db["ignored_msg_ids"].append(msg_id)
                save_msg_ids(msg_db)
                continue

        # 5. Speichern, entpacken, Skript ausführen und neu packen
        temp_zip_path = os.path.join(tempfile.gettempdir(), zip_attachment['name'])
        with open(temp_zip_path, 'wb') as f:
            f.write(res_download.content)

        final_zip_path = os.path.join(OUTPUT_DIR, f"{order_id}.zip")

        try:
            icon_count = process_zip_with_compare_script(temp_zip_path, final_zip_path)
        except subprocess.CalledProcessError as e:
            action, _ = handle_interactive_decision(
                subject,
                clean_text,
                f"Fehler bei compare_request_to_existing_icons.py (Exit-Code: {e.returncode})."
            )
            if action == 'ignore':
                msg_db["ignored_msg_ids"].append(msg_id)
                save_msg_ids(msg_db)
            continue
        finally:
            if os.path.exists(temp_zip_path):
                os.remove(temp_zip_path)

        # 6. Kontingent & Objekt-Struktur verwalten (paid & totalavailable sind standardmäßig null)
        existing_order = db["orders"].get(order_id)
        
        if isinstance(existing_order, dict):
            used_icons = existing_order.get("requested", 0)
            is_paid = existing_order.get("paid", None)
            total_available = existing_order.get("totalavailable", None)
        else:
            used_icons = existing_order if isinstance(existing_order, int) else 0
            is_paid = None
            total_available = None

        db["orders"][order_id] = {
            "paid": is_paid,
            "requested": used_icons + icon_count,
            "totalavailable": total_available
        }
        
        msg_db["processed_msg_ids"].append(msg_id)
        
        save_db(db)
        save_msg_ids(msg_db)
        
        print(f"\n[BESTÄTIGUNG]: Anfrage für Order '{order_id}' verarbeitet.")
        print(f"Icons angefordert: {db['orders'][order_id]['requested']}")

if __name__ == "__main__":
    main()