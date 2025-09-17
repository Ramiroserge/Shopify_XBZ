# Google Drive Setup Guide

This guide will help you set up Google Drive integration for uploading your extracted products.

## Prerequisites

1. A Google account
2. Access to Google Cloud Console

## Step 1: Create Google Cloud Project

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project or select an existing one
3. Note your project name for reference

## Step 2: Enable Google Drive API

1. In the Google Cloud Console, go to "APIs & Services" > "Library"
2. Search for "Google Drive API"
3. Click on it and press "Enable"

## Step 3: Create Credentials

1. Go to "APIs & Services" > "Credentials"
2. Click "Create Credentials" > "OAuth client ID"
3. If prompted, configure the OAuth consent screen:
   - Choose "External" user type
   - Fill in the required fields (App name, User support email, Developer contact)
   - Add your email to test users
4. For Application type, choose "Desktop application"
5. Give it a name (e.g., "XBZ Product Extractor")
6. Click "Create"

## Step 4: Download Credentials

1. After creating the OAuth client, click the download button (⬇️) next to your new credentials
2. Save the downloaded JSON file as `credentials.json` in your project root directory
3. **Important**: Add `credentials.json` to your `.gitignore` file to keep it secure

## Step 5: Update .env File

Add the following line to your `.env` file:

```env
# Google Drive API Credentials
GOOGLE_DRIVE_CREDENTIALS=credentials.json
```

## Step 6: First Run

When you run the extraction script for the first time:

1. The script will open a browser window for Google authentication
2. Sign in with your Google account
3. Grant permission to the application
4. The script will save a `token.json` file for future use
5. **Important**: Add `token.json` to your `.gitignore` file as well

## Usage

### Basic Usage (with Google Drive upload)
```bash
python extract_products.py
```

### Disable Google Drive upload (local CSV only)
```bash
python extract_products.py --no-gdrive
```

### Custom folder name
```bash
python extract_products.py --folder "My Custom Folder"
```

### Custom output file
```bash
python extract_products.py --output "data/output/my_products.csv"
```

## Security Notes

- Never commit `credentials.json` or `token.json` to version control
- These files contain sensitive authentication information
- Keep your Google Cloud project secure and monitor API usage

## Troubleshooting

### Authentication Issues
- Make sure `credentials.json` is in the project root
- Delete `token.json` and try again if authentication fails
- Check that the Google Drive API is enabled in your project

### Permission Issues
- Ensure the OAuth consent screen is properly configured
- Add your email to test users if using external user type
- Check that the application has the necessary scopes

### File Upload Issues
- Verify your internet connection
- Check that the file exists and is accessible
- Ensure you have sufficient Google Drive storage space
