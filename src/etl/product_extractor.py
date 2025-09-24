"""
XBZ Product Extractor

This module extracts products from XBZ API and saves them to CSV format.
"""

import os
import shutil
import csv
import pandas as pd
from typing import List, Dict, Optional
from dotenv import load_dotenv
import sys
from pathlib import Path
from datetime import datetime

# Add src to path to import modules
sys.path.append(str(Path(__file__).parent.parent))
from xbz.xbz_client import XBZClient
from utils.google_drive import GoogleDriveUploader


class ProductExtractor:
    """Extracts products from XBZ API and saves to CSV."""
    
    def __init__(self, upload_to_gdrive: bool = True, gdrive_folder: str = "XBZ Products"):
        """Initialize the extractor with credentials from .env file."""
        load_dotenv()
        
        self.api_token = os.getenv('XBZ_API_TOKEN')
        self.cnpj = os.getenv('XBZ_CNPJ')
        self.upload_to_gdrive = upload_to_gdrive
        self.gdrive_folder = gdrive_folder
        
        if not self.api_token or not self.cnpj:
            raise ValueError("XBZ_API_TOKEN and XBZ_CNPJ must be set in .env file")
        
        self.client = XBZClient(token=self.api_token, cnpj=self.cnpj)
        
        # Initialize Google Drive uploader if needed
        if self.upload_to_gdrive:
            self.gdrive_uploader = GoogleDriveUploader()
    
    def generate_timestamped_filename(self, base_name: str = "products", extension: str = "csv") -> str:
        """Generate a timestamped filename in the format: base_name-YYYY-MM-DD_HH-MM-SS.extension (Windows-safe)"""
        from datetime import timezone, timedelta
        
        # Create UTC-3 timezone (3 hours behind UTC)
        utc_minus_3 = timezone(timedelta(hours=-3))
        
        # Get current time in UTC-3
        now = datetime.now(utc_minus_3)
        
        # Format date as YYYY-MM-DD and time as HH:MM:SS
        date_str = now.strftime("%Y-%m-%d")
        # Use hyphens in time to be Windows/NTFS-safe
        time_str = now.strftime("%H-%M-%S")
        
        return f"{base_name}-{date_str}_{time_str}.{extension}"
        
    def extract_products(self) -> List[Dict]:
        """Extract products from XBZ API."""
        try:
            print("Extracting products from XBZ API...")
            products = self.client.get_products()
            print(f"Successfully extracted {len(products)} products from XBZ API")
            return products
        except Exception as e:
            print(f"Error extracting products from XBZ API: {e}")
            raise
    
    def save_to_csv(self, products: List[Dict], output_path: str = None) -> str:
        """Save products to CSV file.
        
        Returns:
            str: The actual file path where the CSV was saved
        """
        if not products:
            print("No products to save")
            return None
        
        # Always generate timestamped filename for now (temporary fix)
        filename = self.generate_timestamped_filename()
        output_path = f"data/output/{filename}"
        print(f"Generated timestamped filename: {filename}")
        print(f"Using output path: {output_path}")
        
        # Ensure output directory exists
        os.makedirs(os.path.dirname(output_path), exist_ok=True)
        
        # Convert to DataFrame for easier CSV handling
        df = pd.DataFrame(products)
        
        # Save to CSV
        df.to_csv(output_path, index=False, encoding='utf-8')
        print(f"Products saved to {output_path}")

        # Also write a stable copy for downstream processes in the same run
        latest_path = os.path.join("data", "output", "products-latest.csv")
        try:
            shutil.copyfile(output_path, latest_path)
            print(f"Latest CSV pointer updated: {latest_path}")
        except Exception as copy_err:
            print(f"Warning: failed to update latest CSV pointer: {copy_err}")
        
        # Print basic info about the data
        print(f"CSV file contains {len(df)} rows and {len(df.columns)} columns")
        print("Columns:", list(df.columns))
        
        return output_path
    
    def upload_to_google_drive(self, file_path: str) -> bool:
        """Upload CSV file to Google Drive."""
        if not self.upload_to_gdrive:
            print("Google Drive upload is disabled")
            return False
        
        try:
            print(f"Uploading to Google Drive folder: Produtos XBZ")
            
            # Authenticate with Google Drive
            if not self.gdrive_uploader.authenticate():
                print("Failed to authenticate with Google Drive")
                return False
            
            # Upload file to the existing folder (no need to create folder)
            file_id = self.gdrive_uploader.upload_file(file_path)
            
            if file_id:
                print("Successfully uploaded to Google Drive!")
                return True
            else:
                print("Failed to upload to Google Drive")
                return False
                
        except Exception as e:
            print(f"Google Drive upload failed: {e}")
            return False

    def run_extraction(self, output_path: str = None, 
                      upload_to_gdrive: Optional[bool] = None):
        """Run the complete extraction process."""
        try:
            # Extract products
            products = self.extract_products()
            # Save to CSV (will generate timestamped filename if output_path is None)
            actual_output_path = self.save_to_csv(products, output_path)
            
            # Upload to Google Drive if requested
            if upload_to_gdrive is not None:
                self.upload_to_gdrive = upload_to_gdrive
            
            if self.upload_to_gdrive and actual_output_path:
                self.upload_to_google_drive(actual_output_path)
            
            print("Product extraction completed successfully!")
            return products
            
        except Exception as e:
            print(f"Extraction failed: {e}")
            raise


# Main function removed - use main.py in project root instead
