"""
Google Drive Integration Module

This module handles uploading files to Google Drive using the Google Drive API.
"""

import os
import json
import yaml
from typing import Optional
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from dotenv import load_dotenv


class GoogleDriveUploader:
    """Handles file uploads to Google Drive."""
    
    def __init__(self, config_path: str = "config/config.yaml"):
        """
        Initialize the Google Drive uploader.
        
        Args:
            config_path: Path to the configuration YAML file
        """
        load_dotenv()
        
        self.config_path = config_path
        self.service = None
        self.folder_id = None
        self.credentials_file = None
        self.scopes = None
        
        # Load configuration
        self._load_config()
    
    def _load_config(self):
        """Load configuration from YAML file."""
        try:
            with open(self.config_path, 'r') as file:
                config = yaml.safe_load(file)
            
            google_drive_config = config.get('google_drive', {})
            self.credentials_file = google_drive_config.get('credentials_file', 'config/google_drive_credentials.json')
            self.folder_id = google_drive_config.get('folder_id')
            self.scopes = google_drive_config.get('scopes', ['https://www.googleapis.com/auth/drive.file'])
            
        except Exception as e:
            print(f"Error loading configuration: {e}")
            # Fallback to default values
            self.credentials_file = 'config/google_drive_credentials.json'
            self.folder_id = '1auL1zKpEc3eRwV930XFsy3jDoQJzhDY7'
            self.scopes = ['https://www.googleapis.com/auth/drive.file', 'https://www.googleapis.com/auth/drive']
        
    def authenticate(self) -> bool:
        """
        Authenticate with Google Drive API using service account.
        
        Returns:
            bool: True if authentication successful, False otherwise
        """
        try:
            if not os.path.exists(self.credentials_file):
                print(f"Error: {self.credentials_file} not found!")
                print("Please ensure the Google Drive service account credentials file exists.")
                return False
            
            # Load service account credentials
            credentials = service_account.Credentials.from_service_account_file(
                self.credentials_file, 
                scopes=self.scopes
            )
            
            # Build the service
            self.service = build('drive', 'v3', credentials=credentials)
            print("Successfully authenticated with Google Drive using service account")
            print(f"Service account: {credentials.service_account_email}")
            return True
            
        except Exception as e:
            print(f"Authentication failed: {e}")
            return False
    
    def upload_file(self, file_path: str, folder_id: Optional[str] = None, 
                   file_name: Optional[str] = None) -> Optional[str]:
        """
        Upload a file to Google Drive.
        
        Args:
            file_path: Local path to the file to upload
            folder_id: ID of the Google Drive folder to upload to (optional, uses configured folder if not provided)
            file_name: Name for the file in Google Drive (optional, uses original name if not provided)
            
        Returns:
            str: File ID of the uploaded file, or None if upload failed
        """
        if not self.service:
            print("Not authenticated. Please call authenticate() first.")
            return None
        
        if not os.path.exists(file_path):
            print(f"File not found: {file_path}")
            return None
        
        try:
            # Use provided folder_id or default to configured folder
            target_folder_id = folder_id or self.folder_id
            
            # Prepare file metadata
            file_metadata = {
                'name': file_name or os.path.basename(file_path)
            }
            
            if target_folder_id:
                file_metadata['parents'] = [target_folder_id]
            
            # Determine MIME type based on file extension
            file_extension = os.path.splitext(file_path)[1].lower()
            mime_type = 'text/csv' if file_extension == '.csv' else 'application/octet-stream'
            
            # Upload the file
            media = MediaFileUpload(file_path, mimetype=mime_type)
            
            # Try to upload to shared drive first, then regular drive
            try:
                # First try with supportsAllDrives parameter for shared drives
                file = self.service.files().create(
                    body=file_metadata, 
                    media_body=media, 
                    fields='id,name,webViewLink',
                    supportsAllDrives=True
                ).execute()
            except Exception as e:
                if "storageQuotaExceeded" in str(e) or "Service Accounts do not have storage quota" in str(e):
                    print("Service account storage quota exceeded. Trying to upload to shared drive...")
                    # Try to upload to the shared drive folder
                    file = self.service.files().create(
                        body=file_metadata, 
                        media_body=media, 
                        fields='id,name,webViewLink',
                        supportsAllDrives=True
                    ).execute()
                else:
                    raise e
            
            file_id = file.get('id')
            file_name = file.get('name')
            web_link = file.get('webViewLink')
            
            print(f"Successfully uploaded '{file_name}' to Google Drive")
            print(f"File ID: {file_id}")
            print(f"Web Link: {web_link}")
            
            return file_id
            
        except Exception as e:
            print(f"Upload failed: {e}")
            return None
    

def upload_to_google_drive(file_path: str, folder_id: Optional[str] = None, 
                          config_path: str = "config/config.yaml") -> bool:
    """
    Convenience function to upload a file to Google Drive.
    
    Args:
        file_path: Path to the file to upload
        folder_id: ID of the folder to upload to (optional, uses configured folder if not provided)
        config_path: Path to the configuration YAML file
        
    Returns:
        bool: True if upload successful, False otherwise
    """
    uploader = GoogleDriveUploader(config_path)
    
    # Authenticate
    if not uploader.authenticate():
        return False
    
    # Upload file to specified or configured folder
    file_id = uploader.upload_file(file_path, folder_id)
    
    return file_id is not None
