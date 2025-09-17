#!/usr/bin/env python3
"""
XBZ ETL Main Process

This is the main entry point for all ETL processes.
Currently includes:
- Product extraction from XBZ API
- CSV export
- Google Drive upload

Run this from the project root directory.
"""

import argparse
import sys
from pathlib import Path

# Add src to path to import modules
sys.path.append(str(Path(__file__).parent / "src"))

from etl.product_extractor import ProductExtractor
from etl.product_loader import ShopifyProductLoader


def run_product_extraction(args):
    """Run the product extraction process."""
    print("Starting XBZ Product Extraction...")
    print("=" * 50)
    
    try:
        # Initialize extractor with Google Drive settings
        upload_to_gdrive = not args.no_gdrive
        extractor = ProductExtractor(
            upload_to_gdrive=upload_to_gdrive,
            gdrive_folder=args.folder
        )
        
        # Run extraction
        products = extractor.run_extraction(args.output)
        
        print("=" * 50)
        print("Product extraction completed successfully!")
        print(f"Total products extracted: {len(products)}")
        
        if upload_to_gdrive:
            print("Products uploaded to Google Drive!")
        else:
            print("Products saved locally only (Google Drive upload disabled)")
        
        return True
        
    except Exception as e:
        print(f"Product extraction failed: {e}")
        print("\nMake sure you have:")
        print("1. Created a .env file with XBZ_API_TOKEN and XBZ_CNPJ")
        print("2. Installed all dependencies: pip install -r requirements.txt")
        if not args.no_gdrive:
            print("3. Set up Google Drive API credentials (see GOOGLE_DRIVE_SETUP.md)")
        return False


def run_shopify_loading(args):
    """Run the Shopify product loading process."""
    print("Starting Shopify Product Loading...")
    print("=" * 50)
    
    try:
        # Initialize loader
        loader = ShopifyProductLoader()
        
        # Test Shopify connection first
        print("Testing Shopify connection...")
        if not loader.shopify_client.test_connection():
            print("❌ Failed to connect to Shopify!")
            print("\nMake sure you have:")
            print("1. Created a .env file with SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN")
            print("2. Valid Shopify API credentials")
            return False
        
        print("✅ Successfully connected to Shopify!")
        
        # Determine CSV file to use
        csv_path = args.csv_file
        if not csv_path:
            # Find the most recent CSV file
            import glob
            csv_files = glob.glob("data/output/products-*.csv")
            if not csv_files:
                print("❌ No CSV files found in data/output/")
                print("Please run product extraction first or specify a CSV file with --csv-file")
                return False
            
            # Sort by modification time and get the most recent
            csv_path = max(csv_files, key=lambda x: Path(x).stat().st_mtime)
            print(f"Using most recent CSV file: {csv_path}")
        
        # Load products
        print(f"Loading products from: {csv_path}")
        if args.limit:
            print(f"Limiting to {args.limit} products for testing")
        summary = loader.load_products(csv_path, limit=args.limit)
        
        print("=" * 50)
        print("Shopify product loading completed!")
        print(f"📊 Loading Summary:")
        print(f"  Transformation: {summary['transformation']['total_processed']} products processed")
        print(f"  Processing: {summary['processing']['to_create']} to create, {summary['processing']['to_update']} to update")
        print(f"  Execution: {summary['execution']['created']} created, {summary['execution']['updated']} updated")
        print(f"  Collection assignments: {summary['execution']['collection_assignments']}")
        print(f"  Errors: {len(summary['execution']['errors'])}")
        
        if summary['execution']['errors']:
            print("\n⚠️  Errors encountered:")
            for error in summary['execution']['errors'][:5]:  # Show first 5 errors
                print(f"  - {error}")
            if len(summary['execution']['errors']) > 5:
                print(f"  ... and {len(summary['execution']['errors']) - 5} more errors")
        
        return True
        
    except Exception as e:
        print(f"Shopify product loading failed: {e}")
        print("\nMake sure you have:")
        print("1. Created a .env file with SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN")
        print("2. Valid Shopify API credentials")
        return False


def main():
    """Main ETL process entry point."""
    parser = argparse.ArgumentParser(
        description='XBZ ETL Process - Extract products, transform, and load to Shopify',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py                                    # Run all ETL processes (auto-timestamped filename)
  python main.py --no-gdrive                       # Run without Google Drive upload
  python main.py --folder "My Products"            # Use custom Google Drive folder
  python main.py --output "data/output/my.csv"     # Use custom output file (no timestamp)
  python main.py --shopify                          # Load products to Shopify
  python main.py --shopify --csv-file "data/output/products.csv"  # Load specific CSV to Shopify
  python main.py --shopify --limit 5               # Load only 5 products to Shopify
        """
    )
    
    # Product extraction arguments
    parser.add_argument('--no-gdrive', action='store_true', 
                       help='Disable Google Drive upload (only save to local CSV)')
    parser.add_argument('--folder', default='XBZ Products', 
                       help='Google Drive folder name (default: XBZ Products)')
    parser.add_argument('--output', default=None,
                       help='Output CSV file path (default: auto-generated with timestamp)')
    
    # Shopify loading arguments
    parser.add_argument('--shopify', action='store_true',
                       help='Load products to Shopify')
    parser.add_argument('--csv-file', default=None,
                       help='CSV file to load to Shopify (default: use most recent)')
    parser.add_argument('--limit', type=int, default=None,
                       help='Limit number of products to process (for testing)')
    
    # Process selection arguments
    parser.add_argument('--skip-products', action='store_true',
                       help='Skip product extraction (for future use)')
    parser.add_argument('--skip-shopify', action='store_true',
                       help='Skip Shopify loading')
    
    args = parser.parse_args()
    
    print("XBZ ETL Process Starting...")
    print("=" * 60)
    print("Available processes:")
    print("✓ Product extraction from XBZ API")
    print("✓ CSV export")
    print("✓ Google Drive upload")
    print("✓ Shopify product loading (with AI classification)")
    print("=" * 60)
    
    success = True
    
    # Run product extraction (unless skipped)
    if not args.skip_products:
        success = run_product_extraction(args)
        if not success:
            print("\n❌ ETL process failed at product extraction")
            sys.exit(1)
    else:
        print("Skipping product extraction (--skip-products flag used)")
    
    # Run Shopify loading (if requested and not skipped)
    if args.shopify and not args.skip_shopify:
        if success:
            success = run_shopify_loading(args)
            if not success:
                print("\n❌ ETL process failed at Shopify loading")
                sys.exit(1)
        else:
            print("Skipping Shopify loading due to previous failures")
    elif args.skip_shopify:
        print("Skipping Shopify loading (--skip-shopify flag used)")
    elif not args.shopify:
        print("Shopify loading not requested (use --shopify to enable)")
    
    print("\n" + "=" * 60)
    if success:
        print("✅ All ETL processes completed successfully!")
    else:
        print("❌ ETL process failed")
        sys.exit(1)


if __name__ == "__main__":
    main()
