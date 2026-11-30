from fastapi import FastAPI
import httpx
import re
from typing import List, Dict
from collections import defaultdict

app = FastAPI()

TOKEN = "oobs-task-2026"
HEADERS = {"X-Auth-Token": TOKEN}
CRM_URL = "https://test.ooobs.ru/api/v3/crm?page=1"
ERP_URL = "https://test.ooobs.ru/api/v3/erp?page=1"

TRAP_CONTACTS = []

def normalize_phone(phone: str) -> str:
    if not phone: return ""
    digits = re.sub(r'\D', '', phone)
    if not digits: return ""
    if len(digits) == 11 and digits.startswith('7'):
        return '+' + digits
    elif len(digits) == 10:
        return '+7' + digits
    elif len(digits) == 11 and digits.startswith('8'):
        return '+7' + digits[1:]
    return '+' + digits

def normalize_email(email: str) -> str:
    if not email: return ""
    return email.strip().lower()

async def fetch_all_pages(base_url: str) -> List[Dict]:
    records = []
    page = 1
    async with httpx.AsyncClient() as client:
        while True:
            try:
                resp = await client.get(f"{base_url}{page}", headers=HEADERS, timeout=10.0)
                resp.raise_for_status()
                data = resp.json()
                records.extend(data.get("items", []))
                if page >= data.get("total_pages", 1):
                    break
                page += 1
            except Exception as e:
                print(f"Error fetching {base_url}{page}: {e}")
                break
    return records

@app.get("/result")
async def get_result():
    global TRAP_CONTACTS
    
    crm_data = await fetch_all_pages(CRM_URL)
    erp_data = await fetch_all_pages(ERP_URL)
    
    crm_fetched = len(crm_data)
    erp_fetched = len(erp_data)
    
    all_records = []
    records_dropped = 0
    
    for item in crm_data:
        if item.get("status") == "spam":
            records_dropped += 1
            continue
            
        phones = [normalize_phone(item.get("phone"))] if item.get("phone") else []
        emails = [normalize_email(item.get("email"))] if item.get("email") else []
        phones = [p for p in phones if p]
        emails = [e for e in emails if e]
        
        if not phones and not emails:
            records_dropped += 1
            continue
            
        all_records.append({
            "source": "crm",
            "name": item.get("name", ""),
            "phones": phones,
            "emails": emails,
            "amount": item.get("amount", 0),
            "date": item.get("updated_at", "")
        })
        
    for item in erp_data:
        contacts = item.get("contacts", {})
        phones = [normalize_phone(p) for p in contacts.get("phones", [])]
        emails = [normalize_email(e) for e in contacts.get("emails", [])]
        phones = [p for p in phones if p]
        emails = [e for e in emails if e]
        
        if not phones and not emails:
            records_dropped += 1
            continue
            
        all_records.append({
            "source": "1c", 
            "name": item.get("full_name", ""),
            "phones": phones,
            "emails": emails,
            "amount": 0, 
            "date": item.get("changed", "")
        })

    contact_counts = defaultdict(set)
    for i, rec in enumerate(all_records):
        for p in rec["phones"]:
            contact_counts[p].add(i)
        for e in rec["emails"]:
            contact_counts[e].add(i)
            
    trap_contacts = {contact for contact, indices in contact_counts.items() if len(indices) >= 3}
    TRAP_CONTACTS = sorted(list(trap_contacts))
    
    parent = list(range(len(all_records)))
    def find(i):
        if parent[i] == i: return i
        parent[i] = find(parent[i])
        return parent[i]
    def union(i, j):
        root_i, root_j = find(i), find(j)
        if root_i != root_j: parent[root_i] = root_j

    contact_to_indices = defaultdict(list)
    for i, rec in enumerate(all_records):
        valid_phones = [p for p in rec["phones"] if p not in trap_contacts]
        valid_emails = [e for e in rec["emails"] if e not in trap_contacts]
        for c in valid_phones + valid_emails:
            contact_to_indices[c].append(i)
            
    for contact, indices in contact_to_indices.items():
        for idx in range(1, len(indices)):
            union(indices[0], indices[idx])
            
    groups = defaultdict(list)
    for i in range(len(all_records)):
        groups[find(i)].append(i)
        
    unique_clients = 0
    duplicates_merged = 0
    clients_result = []
    
    for root, indices in groups.items():
        unique_clients += 1
        duplicates_merged += (len(indices) - 1)
        
        combined_phones = set()
        combined_emails = set()
        combined_sources = set()
        total_amount = 0
        latest_record = None
        latest_date = ""
        
        for i in indices:
            rec = all_records[i]
            combined_phones.update([p for p in rec["phones"] if p not in trap_contacts])
            combined_emails.update([e for e in rec["emails"] if e not in trap_contacts])
            
            source_name = "erp" if rec["source"] == "1c" else "crm"
            combined_sources.add(source_name)
            
            total_amount += rec["amount"]
            
            if rec["date"] > latest_date:
                latest_date = rec["date"]
                latest_record = rec
                
        clients_result.append({
            "name": latest_record["name"],
            "phones": sorted(list(combined_phones)),
            "emails": sorted(list(combined_emails)),
            "amount": total_amount,
            "sources": sorted(list(combined_sources))
        })

    return {
        "clients": clients_result,
        "stats": {
            "crm_fetched": crm_fetched,
            "erp_fetched": erp_fetched,
            "records_dropped": records_dropped,
            "duplicates_merged": duplicates_merged,
            "unique_clients": unique_clients
        }
    }
