#!/usr/bin/env python3
"""
NSR (National Specialist Register) Malaysia Web Scraper
Scrapes specialist information from https://www.nsr.org.my/list11.asp

This script extracts comprehensive information about all specialists including:
- NSR No, Title, Name, Gender, Field(s) of Practice, Email
- Clinic Name, Clinic Address
- Basic Degree, Basic Degree Awarding Body, Basic Degree Year of Award
- Specialist Degree, Specialist Degree Awarding Body, Specialist Degree Year of Award
"""

import requests
from bs4 import BeautifulSoup
import csv
import time
import re
import html
import pandas as pd
from urllib.parse import urljoin, quote
import logging
from typing import List, Dict, Optional
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path

# Configure logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)

class NSRScraper:
    def __init__(self, delay=0.5, max_workers=10, timeout=30, use_cache=True, cache_dir="nsr_cache"):
        self.base_url = "https://www.nsr.org.my/"
        self.search_url = "https://www.nsr.org.my/list11.asp"
        self.session = requests.Session()
        self.session.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36'
        })
        
        # Performance optimization settings
        self.delay = delay  
        self.max_workers = max_workers  
        self.timeout = timeout
        self.use_cache = use_cache
        self.cache_dir = Path(cache_dir)
        
        # Setup cache directory
        if self.use_cache:
            self.cache_dir.mkdir(exist_ok=True)
            
        # Setup connection pooling
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=20, 
            pool_maxsize=20,
            max_retries=3
        )
        self.session.mount('http://', adapter)
        self.session.mount('https://', adapter)

    def perform_search(self) -> str:
        """
        Perform initial search with empty criteria to get all specialists
        Returns the search results page URL or content
        """
        logger.info("Performing initial search to get all specialists...")
        
        try:
            # First, get the search form page
            response = self.session.get(self.search_url)
            response.raise_for_status()
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Look for the search form
            form = soup.find('form')
            if not form:
                logger.error("Could not find search form on the page")
                return None
            
            # Extract form action and method
            form_action = form.get('action', '')
            form_method = form.get('method', 'post').lower()
            
            # Prepare form data with empty search criteria
            form_data = {}
            for input_field in form.find_all(['input', 'select']):
                field_name = input_field.get('name')
                if field_name:
                    field_type = input_field.get('type', '').lower()
                    if field_type in ['text', 'hidden'] or input_field.name == 'select':
                        form_data[field_name] = input_field.get('value', '')
            
            # Submit the search form
            search_url = urljoin(self.base_url, form_action) if form_action else self.search_url
            
            if form_method == 'post':
                response = self.session.post(search_url, data=form_data)
            else:
                response = self.session.get(search_url, params=form_data)
            
            response.raise_for_status()
            return response.text
            
        except requests.RequestException as e:
            logger.error(f"Error performing search: {e}")
            return None

    def get_specialist_links_from_page(self, page_content: str) -> List[str]:
        """
        Extract specialist detail page links from search results
        """
        specialist_links = []
        soup = BeautifulSoup(page_content, 'html.parser')
        
        # Look for links to specialist detail pages
        for link in soup.find_all('a', href=True):
            href = link['href']
            if 'list1viewdetails.asp' in href or 'Account=' in href:
                full_url = urljoin(self.base_url, href)
                if full_url not in specialist_links:
                    specialist_links.append(full_url)
        
        return specialist_links

    def get_pagination_links(self, page_content: str) -> List[str]:
        """
        Extract pagination links to get all pages of results
        """
        pagination_links = []
        soup = BeautifulSoup(page_content, 'html.parser')
        
        # Look for pagination links
        for link in soup.find_all('a', href=True):
            href = link['href']
            if 'page=' in href or 'list1pview.asp' in href:
                full_url = urljoin(self.base_url, href)
                if full_url not in pagination_links:
                    pagination_links.append(full_url)
        
        return pagination_links

    def clean_text(self, text):
        """Clean and normalize text content"""
        if not text:
            return ""
        text = str(text)
        text = html.unescape(text)  
        text = re.sub(r'\s+', ' ', text)  
        return text.strip()

    def get_field(self, table, label):
        """Extract field value from personal data table (3-column format)"""
        for row in table.find_all('tr'):
            cells = row.find_all('td')
            if len(cells) >= 3:
                if label in cells[1].get_text(strip=True):
                    return self.clean_text(cells[2].get_text())
        return ""

    def get_field2(self, table, label):
        """Extract field value from clinic table (2-column format)"""
        for row in table.find_all('tr'):
            cells = row.find_all('td')
            if len(cells) >= 2:
                if label in cells[0].get_text(strip=True):
                    return self.clean_text(cells[1].get_text())
        return ""

    def extract_awarding_body(self, cell_content):
        """Extract and format awarding body information - simplified version"""
        bold_tag = cell_content.find('b')
        awarding_body_bold = self.clean_text(bold_tag.get_text()) if bold_tag else ""
        all_text = self.clean_text(cell_content.get_text())
        awarding_body_remaining = all_text.replace(awarding_body_bold, "").strip()
        
        # Simply join bold and non-bold text with comma
        if awarding_body_bold and awarding_body_remaining:
            return awarding_body_bold + ", " + awarding_body_remaining
        elif awarding_body_bold:
            return awarding_body_bold
        else:
            return awarding_body_remaining

    def format_qualification_list(self, items):
        """Format list of qualifications as JSON array"""
        if not items:
            return json.dumps([])
        return json.dumps(items, ensure_ascii=False)

    def parse_specialist_details(self, url: str) -> Dict[str, str]:
        """
        Parse specialist details from individual specialist page using enhanced logic
        Now handles multiple clinical practices correctly
        """
        try:
            time.sleep(self.delay)  
            response = self.session.get(url)
            response.raise_for_status()
            response.encoding = 'iso-8859-1'  
            
            soup = BeautifulSoup(response.text, 'html.parser')
            
            # Find tables with table-bordered class
            tables = soup.find_all('table', class_='table-bordered')
            if len(tables) < 3:
                logger.warning(f"Could not find enough tables in {url}")
                return {}
            
            # 1. Personal Data (Table 0) - Always first table
            personal_table = tables[0]
            nsr_no = self.get_field(personal_table, 'NSR No')
            title = self.get_field(personal_table, 'Title')
            name = self.get_field(personal_table, 'Name')
            gender = self.get_field(personal_table, 'Gender')
            field_of_practice = self.get_field(personal_table, 'Field(s) of Practice')
            email = self.get_field(personal_table, 'Email')
            
            # 2. Clinical Practice(s) - Variable number of tables
            # Find all tables with "Clinical Practice(s)" heading
            clinic_names = []
            clinic_addresses = []
            
            for i, table in enumerate(tables[1:], 1):  
                # Check if this table has "Clinical Practice(s)" heading
                heading_cell = table.find('td', string=lambda text: text and 'Clinical Practice(s)' in text)
                if heading_cell:
                    clinic_name = self.get_field2(table, 'Name')
                    clinic_address = self.get_field2(table, 'Address')
                    if clinic_name:
                        clinic_names.append(clinic_name)
                    if clinic_address:
                        clinic_addresses.append(clinic_address)
                    # logger.debug(f"Found clinical practice {len(clinic_names)}: {clinic_name}")
                else:
                    # This table is not a clinical practice table
                    # It's likely the qualifications table
                    qual_table_index = i
                    break
            else:
                # If we went through all tables without finding a non-clinical table
                qual_table_index = len(tables) - 1
            
            # Combine multiple clinical practices with numbering
            clinic_name = self.format_qualification_list(clinic_names)
            clinic_address = self.format_qualification_list(clinic_addresses)
            
            # 3. Qualifications Table - Find by content, not by fixed index
            qual_table = None
            for table in tables:
                # Look for table with "Qualifications" heading
                heading_cell = table.find('td', string=lambda text: text and 'Qualifications' in text)
                if heading_cell:
                    qual_table = table
                    break
            
            if not qual_table:
                logger.warning(f"Could not find qualifications table in {url}")
                # Try fallback to last table
                qual_table = tables[-1]
            # else:
            #     logger.debug(f"Found qualifications table for {name}")
            rows = qual_table.find_all('tr')
            
            # Initialize lists to store multiple qualifications
            basic_degrees = []
            basic_awarding_bodies = []
            basic_years = []
            specialist_degrees = []
            specialist_awarding_bodies = []
            specialist_years = []
            
            for i, row in enumerate(rows):
                cols = row.find_all('td')
                
                # Basic Degree
                if len(cols) == 1 and 'Basic Degree' in cols[0].get_text():
                    # Look for all basic degree records until we hit 'Specialist Degree' or end of table
                    j = i + 1
                    while j < len(rows):
                        current_row = rows[j]
                        current_cols = current_row.find_all('td')
                        
                        # Stop if we hit a header row with 'Specialist Degree'
                        if (len(current_cols) == 1 and 'Specialist Degree' in current_cols[0].get_text()):
                            break
                        
                        # Process basic degree record
                        if len(current_cols) >= 3:
                            degree = self.clean_text(current_cols[0].get_text())
                            if degree:  # Only add if there's actual content
                                basic_degrees.append(degree)
                                basic_awarding_bodies.append(self.extract_awarding_body(current_cols[1]))
                                basic_years.append(self.clean_text(current_cols[2].get_text()))
                        j += 1
                
                # Specialist Degree
                if len(cols) == 1 and 'Specialist Degree' in cols[0].get_text():
                    # Look for all specialist degree records until end of table
                    j = i + 1
                    while j < len(rows):
                        current_row = rows[j]
                        current_cols = current_row.find_all('td', class_='tdlistodd')
                        
                        # Process specialist degree record
                        if len(current_cols) >= 3:
                            degree = self.clean_text(current_cols[0].get_text())
                            if degree:  # Only add if there's actual content
                                specialist_degrees.append(degree)
                                specialist_awarding_bodies.append(self.extract_awarding_body(current_cols[1]))
                                specialist_years.append(self.clean_text(current_cols[2].get_text()))
                        j += 1
            
            # Format qualifications for CSV export
            basic_degree = self.format_qualification_list(basic_degrees)
            basic_awarding_body = self.format_qualification_list(basic_awarding_bodies)
            basic_year = self.format_qualification_list(basic_years)
            specialist_degree = self.format_qualification_list(specialist_degrees)
            specialist_awarding_body = self.format_qualification_list(specialist_awarding_bodies)
            specialist_year = self.format_qualification_list(specialist_years)
            
            # Assemble Data with nested JSON structure
            # Convert field_of_practice string to array if needed
            fields_of_practice = []
            if field_of_practice:
                # Split by common delimiters and clean up
                fields_of_practice = [f.strip() for f in re.split(r'[,;/]', field_of_practice) if f.strip()]
            
            # Build clinic array with nested objects
            clinic_array = []
            for i in range(len(clinic_names)):
                clinic_obj = {
                    "name": clinic_names[i] if i < len(clinic_names) else "",
                    "address": clinic_addresses[i] if i < len(clinic_addresses) else ""
                }
                clinic_array.append(clinic_obj)
            
            # Build basic_degree array with nested objects
            basic_degree_array = []
            for i in range(len(basic_degrees)):
                degree_obj = {
                    "basic_degree": basic_degrees[i] if i < len(basic_degrees) else "",
                    "awarding_body": basic_awarding_bodies[i] if i < len(basic_awarding_bodies) else "",
                    "year_of_award": basic_years[i] if i < len(basic_years) else ""
                }
                basic_degree_array.append(degree_obj)
            
            # Build specialist_degree array with nested objects
            specialist_degree_array = []
            for i in range(len(specialist_degrees)):
                degree_obj = {
                    "specialist_degree": specialist_degrees[i] if i < len(specialist_degrees) else "",
                    "awarding_body": specialist_awarding_bodies[i] if i < len(specialist_awarding_bodies) else "",
                    "year_of_award": specialist_years[i] if i < len(specialist_years) else ""
                }
                specialist_degree_array.append(degree_obj)
            
            specialist_data = {
                "nsr_no": nsr_no,
                "title": title,
                "name": name,
                "gender": gender,
                "field_of_practice": fields_of_practice,
                "email": email,
                "clinic": clinic_array,
                "basic_degree": basic_degree_array,
                "specialist_degree": specialist_degree_array
            }
            
            logger.info(f"Parsed specialist: {specialist_data.get('name', 'Unknown')}")
            return specialist_data
            
        except requests.RequestException as e:
            logger.error(f"Error fetching specialist details from {url}: {e}")
            return {}
        except Exception as e:
            logger.error(f"Error parsing specialist details from {url}: {e}")
            return {}

    def _get_cache_path(self, url: str) -> Path:
        """Get cache file path for a URL"""
        url_hash = str(hash(url)).replace('-', 'neg')
        return self.cache_dir / f"{url_hash}.json"

    def _load_from_cache(self, url: str) -> Optional[Dict[str, str]]:
        """Load specialist data from cache if available"""
        if not self.use_cache:
            return None
            
        cache_path = self._get_cache_path(url)
        if cache_path.exists():
            try:
                with open(cache_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except Exception as e:
                logger.warning(f"Failed to load cache for {url}: {e}")
        return None

    def _save_to_cache(self, url: str, data: Dict[str, str]):
        """Save specialist data to cache"""
        if not self.use_cache or not data:
            return
            
        cache_path = self._get_cache_path(url)
        try:
            with open(cache_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.warning(f"Failed to save cache for {url}: {e}")

    def parse_specialist_details_cached(self, url: str) -> Dict[str, str]:
        """Parse specialist details with caching support"""
        # Try to load from cache first
        cached_data = self._load_from_cache(url)
        if cached_data:
            logger.debug(f"Loaded from cache: {url}")
            return cached_data
        
        # If not in cache, scrape and cache the result
        data = self.parse_specialist_details(url)
        if data:
            self._save_to_cache(url, data)
        
        return data

    def parse_specialists_concurrent(self, specialist_links: List[str]) -> List[Dict[str, str]]:
        """Parse specialists concurrently using ThreadPoolExecutor with improved error handling"""
        all_specialists = []
        completed_count = 0
        failed_count = 0
        total_count = len(specialist_links)
        failed_urls = []
        
        logger.info(f"Starting concurrent processing of {total_count} specialists with {self.max_workers} workers")
        
        with ThreadPoolExecutor(max_workers=self.max_workers) as executor:
            # Submit all tasks
            future_to_url = {
                executor.submit(self._parse_single_specialist_with_delay, url): url 
                for url in specialist_links
            }
            
            # Process completed tasks
            for future in as_completed(future_to_url):
                url = future_to_url[future]
                try:
                    specialist_data = future.result(timeout=self.timeout + 10)  
                    if specialist_data and specialist_data.get('nsr_no'): 
                        all_specialists.append(specialist_data)
                        completed_count += 1
                    else:
                        logger.warning(f"Invalid or empty data from {url}")
                        failed_urls.append(url)
                        failed_count += 1
                    
                    # Progress updates
                    if (completed_count + failed_count) % 50 == 0 or (completed_count + failed_count) == total_count:
                        success_rate = completed_count / (completed_count + failed_count) * 100 if (completed_count + failed_count) > 0 else 0
                        logger.info(f"Progress: {completed_count + failed_count}/{total_count} processed ({success_rate:.1f}% success)")
                        
                except Exception as e:
                    logger.error(f"Error processing {url}: {e}")
                    failed_urls.append(url)
                    failed_count += 1
        
        logger.info(f"Concurrent processing completed. Successfully parsed {completed_count} specialists, {failed_count} failed")
        if failed_urls:
            logger.warning(f"Failed URLs ({len(failed_urls)}): {failed_urls[:5]}..." if len(failed_urls) > 5 else f"Failed URLs: {failed_urls}")
        
        return all_specialists

    def scrape_all_specialists_optimized(self, batch_size=1000, save_progress=True) -> List[Dict[str, str]]:
        """
        Optimized main scraping function with concurrent processing and progress saving
        """
        progress_file = "scraping_progress.json"
        all_specialists = []
        
        # Try to resume from previous progress
        start_index = 0
        if save_progress and os.path.exists(progress_file):
            try:
                with open(progress_file, 'r') as f:
                    progress_data = json.load(f)
                    all_specialists = progress_data.get('specialists', [])
                    start_index = progress_data.get('last_processed_index', 0)
                    logger.info(f"Resuming from specialist {start_index + 1}. Already have {len(all_specialists)} specialists.")
            except Exception as e:
                logger.warning(f"Could not load progress file: {e}")
        
        # Get all specialist links (optimized pagination)
        specialist_links = self._get_all_specialist_links_fast()
        
        if start_index >= len(specialist_links):
            logger.info("All specialists already processed!")
            return all_specialists
        
        remaining_links = specialist_links[start_index:]
        logger.info(f"Processing {len(remaining_links)} remaining specialists out of {len(specialist_links)} total")
        
        # Process in batches to manage memory and save progress
        for i in range(0, len(remaining_links), batch_size):
            batch_links = remaining_links[i:i + batch_size]
            batch_start_index = start_index + i
            
            logger.info(f"Processing batch {i//batch_size + 1}: specialists {batch_start_index + 1} to {batch_start_index + len(batch_links)}")
            
            # Process batch concurrently
            batch_specialists = self.parse_specialists_concurrent(batch_links)
            all_specialists.extend(batch_specialists)
            
            # Save progress
            if save_progress:
                progress_data = {
                    'specialists': all_specialists,
                    'last_processed_index': batch_start_index + len(batch_links),
                    'total_links': len(specialist_links),
                    'timestamp': time.time()
                }
                try:
                    with open(progress_file, 'w') as f:
                        json.dump(progress_data, f, ensure_ascii=False, indent=2)
                    logger.info(f"Progress saved. Total specialists: {len(all_specialists)}")
                except Exception as e:
                    logger.error(f"Failed to save progress: {e}")
        
        # Clean up progress file when complete
        if save_progress and os.path.exists(progress_file):
            os.remove(progress_file)
            logger.info("Scraping completed! Progress file cleaned up.")
        
        # Validate and summarize results
        self.validate_and_summarize_results(specialist_links, all_specialists)
        
        return all_specialists

    def _get_all_specialist_links_fast(self) -> List[str]:
        """
        Fast method to collect all specialist links using concurrent pagination processing
        with improved deduplication
        """
        # Perform initial search
        search_result = self.perform_search()
        if not search_result:
            logger.error("Failed to perform initial search")
            return []
        
        # Use set for O(1) deduplication
        specialist_links_set = set()
        
        # Get specialist links from first page
        first_page_links = self.get_specialist_links_from_page(search_result)
        specialist_links_set.update(first_page_links)
        logger.info(f"Found {len(first_page_links)} specialists on first page")
        
        # Get all pagination links
        pagination_links = self.get_pagination_links(search_result)
        
        if not pagination_links:
            logger.warning("No pagination links found")
            return list(specialist_links_set)
        
        logger.info(f"Found {len(pagination_links)} pagination links to process")
        
        # Process pagination concurrently with thread-safe result collection
        page_results = []
        with ThreadPoolExecutor(max_workers=min(10, len(pagination_links))) as executor:
            future_to_url = {
                executor.submit(self._process_pagination_page, page_url): page_url 
                for page_url in pagination_links
            }
            
            for future in as_completed(future_to_url):
                page_url = future_to_url[future]
                try:
                    page_specialist_links = future.result(timeout=self.timeout)
                    page_results.append((page_url, page_specialist_links))
                    logger.debug(f"Page {page_url}: {len(page_specialist_links)} links")
                except Exception as e:
                    logger.error(f"Error processing pagination page {page_url}: {e}")
        
        # Combine all results with deduplication
        total_before = len(specialist_links_set)
        for page_url, page_links in page_results:
            specialist_links_set.update(page_links)
        
        total_after = len(specialist_links_set)
        logger.info(f"Collected {total_after} total specialist links (added {total_after - total_before} from pagination)")
        
        # Convert back to list and sort for consistency
        specialist_links = sorted(list(specialist_links_set))
        return specialist_links

    def _process_pagination_page(self, page_url: str) -> List[str]:
        """Process a single pagination page and return specialist links"""
        try:
            time.sleep(self.delay)  # Respectful delay
            response = self.session.get(page_url, timeout=self.timeout)
            response.raise_for_status()
            return self.get_specialist_links_from_page(response.text)
        except Exception as e:
            logger.error(f"Error processing pagination page {page_url}: {e}")
            return []

    def _parse_single_specialist_with_delay(self, url: str) -> Dict[str, str]:
        """Parse single specialist with controlled delay and retry logic"""
        if self.delay > 0:
            time.sleep(self.delay)
        
        # Try up to 3 times for network resilience
        for attempt in range(3):
            try:
                result = self.parse_specialist_details_cached(url)
                if result and result.get('nsr_no'):  
                    return result
                elif attempt < 2: 
                    logger.debug(f"Attempt {attempt + 1} failed for {url}, retrying...")
                    time.sleep(1)  
            except Exception as e:
                if attempt < 2:
                    logger.debug(f"Attempt {attempt + 1} failed for {url}: {e}, retrying...")
                    time.sleep(1)
                else:
                    logger.error(f"All attempts failed for {url}: {e}")
        
        return {} 

    def scrape_all_specialists(self) -> List[Dict[str, str]]:
        """
        Main scraping function to get all specialists
        """
        all_specialists = []
        
        # Perform initial search
        search_result = self.perform_search()
        if not search_result:
            logger.error("Failed to perform initial search")
            return []
        
        # Get specialist links from search results
        specialist_links = self.get_specialist_links_from_page(search_result)
        
        # Get pagination links to find all pages
        pagination_links = self.get_pagination_links(search_result)
        
        # Process pagination to get all specialist links
        processed_pages = set()
        for page_url in pagination_links:
            if page_url not in processed_pages:
                processed_pages.add(page_url)
                try:
                    time.sleep(self.delay)
                    response = self.session.get(page_url)
                    response.raise_for_status()
                    
                    page_specialist_links = self.get_specialist_links_from_page(response.text)
                    for link in page_specialist_links:
                        if link not in specialist_links:
                            specialist_links.append(link)
                    
                    # Get more pagination links from this page
                    more_pagination = self.get_pagination_links(response.text)
                    for link in more_pagination:
                        if link not in pagination_links:
                            pagination_links.append(link)
                    
                    logger.info(f"Processed page: {page_url}, found {len(page_specialist_links)} specialist links")
                    
                except requests.RequestException as e:
                    logger.error(f"Error fetching page {page_url}: {e}")
        
        logger.info(f"Found {len(specialist_links)} specialist links in total")
        
        # Extract details for each specialist
        for i, specialist_url in enumerate(specialist_links, 1):
            logger.info(f"Processing specialist {i}/{len(specialist_links)}: {specialist_url}")
            specialist_data = self.parse_specialist_details(specialist_url)
            if specialist_data:
                all_specialists.append(specialist_data)
            
            # Progress update every 10 specialists
            if i % 10 == 0:
                logger.info(f"Progress: {i}/{len(specialist_links)} specialists processed")
        
        return all_specialists

    def save_to_csv(self, specialists: List[Dict[str, str]], filename: str = 'nsr_specialists.csv'):
        """
        Save scraped data to CSV file with enhanced formatting
        JSON arrays and nested objects are preserved in CSV fields
        """
        if not specialists:
            logger.warning("No specialist data to save")
            return
        
        try:
            # Add index to each record
            indexed_specialists = []
            for idx, specialist in enumerate(specialists, 1):
                record = {'index': str(idx)}
                record.update(specialist)
                indexed_specialists.append(record)
            
            # Create DataFrame for better handling
            df = pd.DataFrame(indexed_specialists)
            
            # Ensure all required columns are present with snake_case names
            required_columns = [
                'index', 'nsr_no', 'title', 'name', 'gender', 'field_of_practice', 'email',
                'clinic', 'basic_degree', 'specialist_degree'
            ]
            
            for col in required_columns:
                if col not in df.columns:
                    if col == 'index':
                        df[col] = range(1, len(df) + 1)
                    elif col in ['field_of_practice']:
                        df[col] = [[] for _ in range(len(df))]
                    elif col in ['clinic', 'basic_degree', 'specialist_degree']:
                        df[col] = [[{}] for _ in range(len(df))]
                    else:
                        df[col] = ''
            
            # Reorder columns with index first
            df = df[required_columns]
            
            # Convert complex fields to JSON strings for CSV export
            df_csv = df.copy()
            for col in ['field_of_practice', 'clinic', 'basic_degree', 'specialist_degree']:
                df_csv[col] = df_csv[col].apply(lambda x: json.dumps(x, ensure_ascii=False) if isinstance(x, (list, dict)) else x)
            
            # Export to CSV (safe for Excel with utf-8-sig)
            df_csv.to_csv(filename, index=False, encoding='utf-8-sig')
            logger.info(f"Successfully saved {len(specialists)} specialists to {filename}")
            
            # Also export to JSON for backup with proper JSON structure
            json_filename = filename.replace('.csv', '.json')
            json_data = df.to_dict('records')
            
            with open(json_filename, 'w', encoding='utf-8') as f:
                json.dump(json_data, f, indent=2, ensure_ascii=False)
            logger.info(f"Backup saved to {json_filename}")
            
        except Exception as e:
            logger.error(f"Error saving to CSV: {e}")

    def validate_and_summarize_results(self, specialist_links: List[str], specialists: List[Dict[str, str]]) -> Dict[str, int]:
        """
        Validate results and provide detailed summary for debugging inconsistencies
        """
        summary = {
            'total_links_found': len(specialist_links),
            'total_specialists_parsed': len(specialists),
            'missing_count': len(specialist_links) - len(specialists),
            'valid_nsr_numbers': 0,
            'duplicate_nsr_numbers': 0,
            'empty_names': 0,
            'empty_fields': 0
        }
        
        # Check for data quality issues
        nsr_numbers_seen = set()
        for specialist in specialists:
            nsr_no = str(specialist.get('nsr_no', '')).strip()
            name = str(specialist.get('name', '')).strip()
            # field_of_practice is now an array
            field = specialist.get('field_of_practice', [])
            field_str = str(field) if field else ''
            
            if nsr_no:
                if nsr_no in nsr_numbers_seen:
                    summary['duplicate_nsr_numbers'] += 1
                    logger.warning(f"Duplicate NSR number found: {nsr_no}")
                else:
                    nsr_numbers_seen.add(nsr_no)
                    summary['valid_nsr_numbers'] += 1
            
            if not name:
                summary['empty_names'] += 1
            
            if not field or (isinstance(field, list) and len(field) == 0):
                summary['empty_fields'] += 1
        
        # Log detailed summary
        logger.info("=== SCRAPING VALIDATION SUMMARY ===")
        logger.info(f"Total specialist links discovered: {summary['total_links_found']}")
        logger.info(f"Total specialists successfully parsed: {summary['total_specialists_parsed']}")
        logger.info(f"Missing specialists (links - parsed): {summary['missing_count']}")
        logger.info(f"Valid NSR numbers: {summary['valid_nsr_numbers']}")
        logger.info(f"Duplicate NSR numbers: {summary['duplicate_nsr_numbers']}")
        logger.info(f"Empty names: {summary['empty_names']}")
        logger.info(f"Empty fields of practice: {summary['empty_fields']}")
        
        if summary['missing_count'] > 0:
            logger.warning(f"INCONSISTENCY DETECTED: {summary['missing_count']} specialists missing!")
            logger.warning("This suggests parsing failures, network timeouts, or invalid data.")
        
        if summary['duplicate_nsr_numbers'] > 0:
            logger.warning(f"DATA QUALITY ISSUE: {summary['duplicate_nsr_numbers']} duplicate NSR numbers found!")
        
        return summary

def test_first_page():
    """
    Test function to scrape all specialists from the first 2 pages
    """
    logger.info("Testing with first 2 pages of specialists...")
    scraper = NSRScraper()
    
    try:
        # Perform initial search to get first page
        search_result = scraper.perform_search()
        if not search_result:
            logger.error("Failed to perform initial search")
            return False
        
        # Get specialist links from first page
        specialist_links = scraper.get_specialist_links_from_page(search_result)
        logger.info(f"Found {len(specialist_links)} specialists on page 1")
        
        if not specialist_links:
            logger.warning("No specialist links found on first page")
            return False
        
        # Get pagination links and process first 2 pages total (page 1 + 1 more)
        pagination_links = scraper.get_pagination_links(search_result)
        pages_processed = 1
        target_pages = 2
        
        # Skip the first pagination link as it's often the same as current page (page=1)
        # Start from page=2 (which is index 1 in pagination_links)
        for page_url in pagination_links[1:]:  
            if pages_processed >= target_pages:
                break
                
            try:
                logger.info(f"Processing page {pages_processed + 1}: {page_url}")
                time.sleep(scraper.delay)
                response = scraper.session.get(page_url)
                response.raise_for_status()
                
                page_specialist_links = scraper.get_specialist_links_from_page(response.text)
                new_links_count = 0
                for link in page_specialist_links:
                    if link not in specialist_links:
                        specialist_links.append(link)
                        new_links_count += 1
                
                logger.info(f"Found {len(page_specialist_links)} specialists on page {pages_processed + 1} ({new_links_count} new)")
                pages_processed += 1
                
            except requests.RequestException as e:
                logger.error(f"Error fetching page {page_url}: {e}")
                break
        
        logger.info(f"Total specialists found across {pages_processed} pages: {len(specialist_links)}")
        
        # Extract details for each specialist on first page
        all_specialists = []
        for i, specialist_url in enumerate(specialist_links, 1):
            logger.info(f"Processing specialist {i}/{len(specialist_links)}: {specialist_url}")
            specialist_data = scraper.parse_specialist_details(specialist_url)
            if specialist_data:
                all_specialists.append(specialist_data)
                # Log each specialist's basic info
                logger.info(f"  Parsed: {specialist_data.get('name', 'Unknown')} - {specialist_data.get('nsr_no', 'No NSR')}")
        
        if all_specialists:
            logger.info(f"Successfully parsed {len(all_specialists)} specialists from first {pages_processed} pages")
            
            # Save to both CSV and JSON with explicit paths
            import os
            desktop_path = "/Users/ooichienzhen/Desktop"
            csv_filename = os.path.join(desktop_path, 'test_first_2_pages_specialists.csv')
            json_filename = os.path.join(desktop_path, 'test_first_2_pages_specialists.json')
            
            logger.info(f"Saving files to: {desktop_path}")
            scraper.save_to_csv(all_specialists, csv_filename)
            
            # Verify files were created
            if os.path.exists(csv_filename):
                logger.info(f"✓ CSV file created: {csv_filename}")
            else:
                logger.error(f"✗ CSV file NOT created: {csv_filename}")
                
            if os.path.exists(json_filename):
                logger.info(f"✓ JSON file created: {json_filename}")
            else:
                logger.error(f"✗ JSON file NOT created: {json_filename}")
            
            # Summary log
            logger.info(f"\n=== FIRST {pages_processed} PAGES RESULTS SUMMARY ===")
            for i, specialist in enumerate(all_specialists, 1):
                fields = specialist.get('field_of_practice', [])
                field_str = ', '.join(fields) if isinstance(fields, list) else str(fields)
                logger.info(f"{i:2d}. {specialist.get('name', 'Unknown'):30} | NSR: {specialist.get('nsr_no', 'N/A'):15} | Field: {field_str}")
            
            return True
        else:
            logger.error("No specialist data could be parsed from first page")
            return False
    
    except Exception as e:
        logger.error(f"Error in first page test: {e}")
        return False

def test_single_specialist():
    """
    Test function to verify parsing with a single specialist
    """
    logger.info("Testing with single specialist...")
    scraper = NSRScraper()
    
    # Test with the URL from the notebook
    test_url = "https://www.nsr.org.my/list1viewdetails.asp?Account=N-0-100217"
    specialist_data = scraper.parse_specialist_details(test_url)
    
    if specialist_data:
        logger.info("Test successful! Parsed data:")
        for key, value in specialist_data.items():
            logger.info(f"  {key}: {value}")
        
        # Save test result with explicit paths (same format as other tests)
        import os
        desktop_path = "/Users/ooichienzhen/Desktop"
        csv_filename = os.path.join(desktop_path, 'test_single_specialist.csv')
        json_filename = os.path.join(desktop_path, 'test_single_specialist.json')
        
        logger.info(f"Saving files to: {desktop_path}")
        scraper.save_to_csv([specialist_data], csv_filename)
        
        # Verify files were created
        if os.path.exists(csv_filename):
            logger.info(f"✓ CSV file created: {csv_filename}")
        else:
            logger.error(f"✗ CSV file NOT created: {csv_filename}")
            
        if os.path.exists(json_filename):
            logger.info(f"✓ JSON file created: {json_filename}")
        else:
            logger.error(f"✗ JSON file NOT created: {json_filename}")
        
        return True
    else:
        logger.error("Test failed - no data extracted")
        return False

def main():
    """
    Main function to run the scraper
    """
    import sys
    import argparse
    
    parser = argparse.ArgumentParser(description='NSR Malaysia Specialist Scraper')
    parser.add_argument('--test', action='store_true', help='Test mode')
    parser.add_argument('--single', action='store_true', help='Test with single specialist')
    parser.add_argument('--fast', action='store_true', help='Use optimized fast scraping')
    parser.add_argument('--workers', type=int, default=10, help='Number of concurrent workers (default: 10)')
    parser.add_argument('--delay', type=float, default=0.5, help='Delay between requests in seconds (default: 0.5)')
    parser.add_argument('--batch-size', type=int, default=1000, help='Batch size for progress saving (default: 1000)')
    parser.add_argument('--no-cache', action='store_true', help='Disable caching')
    
    args = parser.parse_args()
    
    # Check if user wants to test first
    if args.test:
        if args.single:
            # Test with single specialist (legacy behavior)
            test_single_specialist()
        else:
            # Test with first 2 pages (new default behavior)
            test_first_page()
        return
    
    logger.info("Starting NSR Malaysia Specialist Scraper...")
    logger.info("Available options:")
    logger.info("  --test              Test with first 2 pages of specialists")
    logger.info("  --test --single     Test with a single specialist")
    logger.info("  --fast              Use optimized concurrent scraping (RECOMMENDED)")
    logger.info("  --workers N         Set number of concurrent workers (default: 10)")
    logger.info("  --delay N           Set delay between requests (default: 0.5)")
    logger.info("  --batch-size N      Set batch size for progress saving (default: 1000)")
    logger.info("  --no-cache          Disable caching")
    
    # Create scraper with optimized settings
    scraper = NSRScraper(
        delay=args.delay,
        max_workers=args.workers,
        use_cache=not args.no_cache
    )
    
    try:
        if args.fast:
            logger.info(f"Using FAST MODE with {args.workers} workers and {args.delay}s delay")
            # Use optimized scraping
            specialists = scraper.scrape_all_specialists_optimized(
                batch_size=args.batch_size
            )
        else:
            logger.info("Using STANDARD MODE (slower but more conservative)")
            # Use original scraping method
            specialists = scraper.scrape_all_specialists()
        
        if specialists:
            # Save to CSV on Desktop
            import os
            desktop_path = "/Users/ooichienzhen/Desktop"
            csv_filename = os.path.join(desktop_path, 'nsr_specialists.csv')
            scraper.save_to_csv(specialists, csv_filename)
            logger.info(f"Scraping completed successfully. Found {len(specialists)} specialists.")
        else:
            logger.warning("No specialists found. Please check the website structure or network connection.")
    
    except KeyboardInterrupt:
        logger.info("Scraping interrupted by user")
        logger.info("Progress has been saved. You can resume by running the same command again.")
    except Exception as e:
        logger.error(f"Unexpected error during scraping: {e}")

if __name__ == "__main__":
    main()
