import os
import requests
import re
from urllib.parse import urlparse
from mcp.server import FastMCP
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Initialize MCP Server
mcp = FastMCP("Job Lead Converter")

# Configuration
RAPIDAPI_KEY = os.getenv("RAPIDAPI_KEY")
TECH_CHECKER_KEY = os.getenv("TECHNOLOGY_CHECKER_KEY")
HUNTER_API_KEY = os.getenv("HUNTER_API_KEY")

# --- HELPER FUNCTIONS ---

def extract_domain(url):
    """Extracts the root domain from a URL (e.g., 'https://www.example.com/careers' -> 'example.com')"""
    if not url:
        return None
    
    # Add scheme if missing for parsing
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
        
    parsed_url = urlparse(url)
    domain = parsed_url.netloc or parsed_url.path
    
    # Remove 'www.' if present
    if domain.startswith('www.'):
        domain = domain[4:]
        
    return domain

# --- MCP TOOLS ---

@mcp.tool()
def search_jobs(query: str, location: str = "United States", num_pages: str = "1") -> list | dict:
    """
    Searches for jobs using JSearch API (via RapidAPI).
    Returns a list of companies that are hiring or an error dictionary.
    """
    print(f"Searching for jobs: {query} in {location}...")
    
    url = "https://jsearch.p.rapidapi.com/search"
    
    # Construct the query string as required by JSearch
    querystring = {
        "query": f"{query} in {location}",
        "page": "1",
        "num_pages": num_pages,
        "country": "us",
        "date_posted": "all"
    }
    
    headers = {
        "x-rapidapi-key": RAPIDAPI_KEY,
        "x-rapidapi-host": "jsearch.p.rapidapi.com"
    }
    
    try:
        response = requests.get(url, headers=headers, params=querystring)
        response.raise_for_status()
        data = response.json()
        
        jobs = []
        # JSearch returns data under the 'data' key
        for job in data.get("data", []):
            domain = extract_domain(job.get("employer_website"))
            
            jobs.append({
                "job_title": job.get("job_title"),
                "company_name": job.get("employer_name"),
                "company_domain": domain,
                "job_posting_url": job.get("job_apply_link"),
                "location": job.get("job_city")
            })
            
        return jobs
        
    except Exception as e:
        return {"error": f"Job search failed: {str(e)}"}

@mcp.tool()
def enrich_company(domain: str) -> dict:
    """
    Enriches a company domain with detailed data using TechnologyChecker API.
    Returns industry, size, technology stack, etc.
    """
    if not domain:
        return {"error": "No domain provided"}
        
    print(f"Enriching company data for: {domain}...")
    
    url = f"https://api.technologychecker.io/v1/domain/{domain}"
    
    headers = {
        "Authorization": f"Bearer {TECH_CHECKER_KEY}",
        "Accept": "application/json"
    }
    
    try:
        response = requests.get(url, headers=headers)
        
        # Check for 404 or other errors
        if response.status_code == 404:
            return {"error": "Company not found in TechnologyChecker database"}
            
        response.raise_for_status()
        return response.json()
        
    except Exception as e:
        return {"error": f"Company enrichment failed: {str(e)}"}

@mcp.tool()
def find_lead_email(domain: str, company_name: str) -> dict:
    """
    Finds a decision-maker's email and name at a given company domain using Hunter.io.
    Uses domain search to find the most relevant lead.
    """
    if not domain:
        return {"error": "No domain provided"}
        
    print(f"Finding leads for domain: {domain}...")
    
    # Hunter.io Domain Search Endpoint
    url = "https://api.hunter.io/v2/domain-search"
    
    params = {
        "domain": domain,
        "api_key": HUNTER_API_KEY,
        "limit": 5  # Get top 5 most relevant emails
    }
    
    try:
        response = requests.get(url, params=params)
        response.raise_for_status()
        data = response.json()
        
        # Extract the most senior person (often listed first)
        emails = data.get("data", {}).get("emails", [])
        
        if not emails:
            return {"error": "No leads found for this domain"}
            
        # For simplicity, return the first result (often the most senior)
        # You can add logic here to filter by title (e.g., "CEO", "CTO", "Manager")
        top_lead = emails[0]
        
        return {
            "name": f"{top_lead.get('first_name', '')} {top_lead.get('last_name', '')}",
            "email": top_lead.get("value"),
            "title": top_lead.get("position"),
            "confidence": top_lead.get("confidence"),
            "source": "Hunter.io"
        }
        
    except Exception as e:
        return {"error": f"Lead finding failed: {str(e)}"}

# --- MASTER PIPELINE TOOL ---

@mcp.tool()
def generate_sales_leads(job_query: str, location: str = "United States") -> list | dict:
    """
    Master pipeline: Finds hiring companies, enriches their data, and finds lead emails.
    Returns a complete list of qualified sales leads with contact details, or an error dictionary.
    """
    print(f"=== Starting Lead Generation Pipeline for: {job_query} in {location} ===")
    
    # 1. Search for Jobs
    jobs = search_jobs(job_query, location)
    
    if isinstance(jobs, dict) and "error" in jobs:
        return [jobs] # Return error
    
    qualified_leads = []
    
    for job in jobs[:5]:  # Limit to top 5 results for speed/cost
        company_name = job.get("company_name")
        domain = job.get("company_domain")
        
        if not domain:
            print(f"Skipping {company_name} - no domain found.")
            continue
            
        # 2. Enrich Company
        company_data = enrich_company(domain)
        
        if "error" in company_data:
            print(f"Could not enrich {company_name}: {company_data['error']}")
            company_data = {}  # Continue without enrichment
            
        # 3. Find Lead Email
        lead_info = find_lead_email(domain, company_name)
        
        if "error" in lead_info:
            print(f"Could not find lead for {company_name}: {lead_info['error']}")
            continue  # Skip if no lead found
            
        # Compile the final lead object
        lead = {
            "company_name": company_name,
            "industry": company_data.get("industry", "Unknown"),
            "company_size": company_data.get("size", "Unknown"),
            "hiring_for": job.get("job_title"),
            "decision_maker": lead_info.get("name"),
            "decision_maker_title": lead_info.get("title"),
            "email": lead_info.get("email"),
            "confidence_score": lead_info.get("confidence"),
            "job_posting_url": job.get("job_posting_url"),
            "company_domain": domain
        }
        
        qualified_leads.append(lead)
        
    print(f"=== Pipeline Complete. Found {len(qualified_leads)} leads. ===")
    return qualified_leads

if __name__ == "__main__":
    mcp.run()