import json
import re
from pathlib import Path
import streamlit as st
import requests
from pprint import pprint

st.set_page_config(page_title="Company Data Explorer", layout="wide")
BASE_DIR = Path(__file__).parent
GLEIF_DIR = BASE_DIR / "GLEIF"
OS_DIR = BASE_DIR / "opensanctions"

# OpenSanctions API endpoint for sanctions matching:
URL = "https://api.opensanctions.org/match/sanctions?algorithm=logic-v2"


# Create a reusable session with your API key
def create_session(api_key):
    if not api_key:
        raise ValueError("OpenSanctions API key is required.")

    session = requests.Session()
    session.headers["Authorization"] = f"ApiKey {api_key}"
    return session


def search_company(company_name: str, jurisdiction: str = "Russia", api_key: str = ""):
    """
    Function to search company via OpenSanctions API.
    Input:
        company_name (str): Name of company
        jurisdiction (str): Optional country (default: Russia)
        api_key (str): OpenSanctions API key

    Output:
        Results from sanctions database
    """
    session = create_session(api_key)

    # Prepare query:
    query = {
        "queries": {
            "company_query": {
                "schema": "Company",
                "properties": {
                    "name": [company_name],
                    "jurisdiction": [jurisdiction],
                },
            }
        }
    }

    # Optional scoring settings
    params = {"algorithm": "best"}

    # Send request
    response = session.post(URL, json=query, params=params)
    response.raise_for_status()

    # Get response for 'company_query'
    results = response.json().get("responses", {}).get("company_query", {})

    return results


def search_by_company_name(company_name, page=1, size=5):
    base_url = "https://api.gleif.org/api/v1/lei-records"
    params = {
        "filter[entity.legalName]": company_name,
        "page[number]": page,
        "page[size]": size,
    }
    resp = requests.get(base_url, params=params)
    resp.raise_for_status()
    return resp.json()


def get_lei_record(lei_code):
    base_url = "https://api.gleif.org/api/v1/lei-records"
    params = {"filter[lei]": lei_code, "page[number]": 1, "page[size]": 1}
    resp = requests.get(base_url, params=params)
    resp.raise_for_status()
    data = resp.json()
    if data.get("data"):
        return data["data"][0]
    return None


@st.cache_data(show_spinner=False)
def load_json_folder(folder: Path):
    data = {}
    if not folder.exists():
        return data
    for file in sorted(folder.glob("*.json")):
        try:
            with file.open("r", encoding="utf-8") as f:
                content = json.load(f)
            data[file.name] = content
        except Exception as e:
            data[file.name] = {"_error": str(e)}
    return data


def normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def display_gleif_details(data):
    if not data or not isinstance(data, dict):
        st.write("Data is not available.")
        return

    attrs = data.get("attributes", {})
    entity = attrs.get("entity", {})

    st.write("**Company Name:**", entity.get("legalName", {}).get("name", "N/A"))
    st.write("**LEI ID:**", attrs.get("lei", "N/A"))
    st.write("**Jurisdiction:**", entity.get("jurisdiction", "N/A"))
    st.write("**Status:**", entity.get("status", "N/A"))
    st.write("**Category:**", entity.get("category", "N/A"))
    st.write("**Legal Form:**", entity.get("legalForm", {}).get("id", "N/A"))
    st.write(
        "**Legal Address:**",
        ", ".join(entity.get("legalAddress", {}).get("addressLines", []))
        + f", {entity.get('legalAddress', {}).get('city', '')}, {entity.get('legalAddress', {}).get('country', '')}",
    )
    st.write(
        "**Headquarters Address:**",
        ", ".join(entity.get("headquartersAddress", {}).get("addressLines", []))
        + f", {entity.get('headquartersAddress', {}).get('city', '')}, {entity.get('headquartersAddress', {}).get('country', '')}",
    )
    st.write(
        "**Registration Status:**", attrs.get("registration", {}).get("status", "N/A")
    )
    st.write(
        "**Initial Registration Date:**",
        attrs.get("registration", {}).get("initialRegistrationDate", "N/A"),
    )
    st.write(
        "**Last Update Date:**",
        attrs.get("registration", {}).get("lastUpdateDate", "N/A"),
    )
    st.write(
        "**Managing LOU:**", attrs.get("registration", {}).get("managingLou", "N/A")
    )
    # Add more fields as needed


def display_opensanctions_details(data):
    if not data or not isinstance(data, dict):
        st.write("Data is not available.")
        return

    responses = data.get("responses", {})
    company_query = responses.get("company_query", {})

    st.write("**Query Status:**", company_query.get("status", "N/A"))
    st.write("**Total Results:**", company_query.get("total", {}).get("value", 0))
    st.write("**Query Schema:**", company_query.get("query", {}).get("schema", "N/A"))
    st.write("**Query Properties:**")
    props = company_query.get("query", {}).get("properties", {})
    for key, value in props.items():
        st.write(f"  - {key}: {', '.join(value) if isinstance(value, list) else value}")

    results = company_query.get("results", [])
    if results:
        st.write("**Results:**")
        for i, res in enumerate(results):
            st.write(
                f"  {i+1}. {res.get('caption', 'N/A')} - Score: {res.get('score', 'N/A')}"
            )
    else:
        st.write("No results found.")


def display_name_from_filename(fname: str) -> str:
    base = fname.rsplit(".", 1)[0]
    base = base.replace("_", " ")
    # Handle stray punctuation or double spaces
    base = re.sub(r"\s+", " ", base).strip()
    return base.title()


@st.cache_data(show_spinner=False)
def build_company_index(gleif_files, os_files):
    # Map normalized company key to sources
    index = {}

    def add_record(src, filename, payload):
        key = normalize(filename.rsplit(".", 1)[0])
        entry = index.setdefault(
            key,
            {
                "display_name": display_name_from_filename(filename),
                "gleif": None,
                "opensanctions": None,
            },
        )
        entry[src] = payload

    for fn, payload in gleif_files.items():
        add_record("gleif", fn, payload)
    for fn, payload in os_files.items():
        add_record("opensanctions", fn, payload)

    # Attempt to improve display name if GLEIF has legal name
    for key, entry in index.items():
        gleif = entry.get("gleif")
        if gleif and isinstance(gleif, dict):
            try:
                legal = gleif["attributes"]["entity"]["legalName"]["name"]
                if legal:
                    entry["display_name"] = legal
            except Exception:
                pass
    return index


# Load data
gleif_files = load_json_folder(GLEIF_DIR)
opensanctions_files = load_json_folder(OS_DIR)
index = build_company_index(gleif_files, opensanctions_files)

st.title("Company Data Explorer")
st.caption("Search and view company data from GLEIF and OpenSanctions APIs.")

# Sidebar inputs
company_name = st.sidebar.text_input("Company Name", "")
lei_id = st.sidebar.text_input("LEI ID", "")
country = st.sidebar.text_input("Country", "USA")
api_key = st.sidebar.text_input("OpenSanctions API Key", "", type="password")

if st.sidebar.button("Search and Save"):
    if company_name or lei_id:
        os_result = None
        # Search OpenSanctions if company_name and country
        if company_name and country:
            if not api_key:
                st.error("OpenSanctions API key is required.")
            else:
                try:
                    os_result = search_company(company_name, country, api_key)
                    filename = f"{company_name.replace(' ','_').lower()}.json"
                    with open(OS_DIR / filename, "w") as f:
                        json.dump(os_result, f, indent=2)
                    st.success(f"Saved OpenSanctions data for {company_name}")
                except Exception as e:
                    st.error(f"OpenSanctions error: {e}")

        # Search GLEIF
        gleif_data = None
        if lei_id:
            try:
                gleif_data = get_lei_record(lei_id)
            except Exception as e:
                st.error(f"GLEIF LEI search error: {e}")
        if not gleif_data and company_name:
            try:
                result = search_by_company_name(company_name)
                if result.get("data"):
                    gleif_data = result["data"][0]
            except Exception as e:
                st.error(f"GLEIF name search error: {e}")
        if gleif_data:
            filename = f"{lei_id or company_name.replace(' ','_').lower()}.json"
            with open(GLEIF_DIR / filename, "w") as f:
                json.dump(gleif_data, f, indent=2)
            st.success("Saved GLEIF data")
        else:
            st.warning("GLEIF data not found.")

        # Reload data after saving
        gleif_files = load_json_folder(GLEIF_DIR)
        opensanctions_files = load_json_folder(OS_DIR)
        index = build_company_index(gleif_files, opensanctions_files)

        # Display the data individually
        st.header(company_name or lei_id or "Search Results")

        col1, col2 = st.columns(2)
        with col1:
            st.subheader("GLEIF Details")
            if gleif_data:
                display_gleif_details(gleif_data)
            else:
                st.write("Data is not available.")
        with col2:
            st.subheader("OpenSanctions Details")
            if os_result:
                display_opensanctions_details(os_result)
            else:
                st.write("Data is not available.")

        # Expanders for raw JSON
        with st.expander("Raw GLEIF JSON", expanded=False):
            if gleif_data:
                st.json(gleif_data)
            else:
                st.write("Data is not available.")

        with st.expander("Raw OpenSanctions JSON", expanded=False):
            if os_result:
                st.json(os_result)
            else:
                st.write("Data is not available.")
    else:
        st.warning("Enter Company Name or LEI ID.")

# st.sidebar.markdown("---")
# st.sidebar.write("Loaded:")
# st.sidebar.write(f"GLEIF files: {len(gleif_files)}")
# st.sidebar.write(f"OpenSanctions files: {len(opensanctions_files)}")
