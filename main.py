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
import logging
import time
from pathlib import Path

# Add src to path to import modules
sys.path.append(str(Path(__file__).parent / "src"))

from etl.product_extractor import ProductExtractor
from etl.product_loader import ShopifyProductLoader
from utils.resilience import resilient_operation, log_operation_metrics
from utils.health_server import start_health_server

# Configure comprehensive logging
def setup_logging():
    """Setup comprehensive logging configuration with file logging and clean console output."""
    import os
    from datetime import datetime
    
    # Get log directory from environment or use default
    log_dir = os.getenv('LOG_DIR', 'logs')
    
    # Ensure logs directory exists
    Path(log_dir).mkdir(parents=True, exist_ok=True)
    
    # Create timestamped log files
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    
    # Configure root logger
    log_level = logging.INFO
    if os.getenv('LOG_LEVEL'):
        log_level = getattr(logging, os.getenv('LOG_LEVEL').upper(), logging.INFO)
    
    # Create formatters
    detailed_formatter = logging.Formatter(
        '%(asctime)s - %(name)s - %(levelname)s - %(funcName)s:%(lineno)d - %(message)s'
    )
    progress_formatter = logging.Formatter(
        '%(message)s'  # Clean progress messages without timestamps
    )
    
    # Configure root logger
    root_logger = logging.getLogger()
    root_logger.setLevel(logging.DEBUG)  # Capture everything to files
    
    # Remove existing handlers
    for handler in root_logger.handlers[:]:
        root_logger.removeHandler(handler)
    
    # Console handler - ONLY for progress and critical errors
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.WARNING)  # Only show warnings and errors on console
    console_handler.setFormatter(progress_formatter)
    root_logger.addHandler(console_handler)
    
    # File handler for ALL detailed logs
    file_handler = logging.FileHandler(f'{log_dir}/etl-{timestamp}.log', mode='a', encoding='utf-8')
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(detailed_formatter)
    root_logger.addHandler(file_handler)
    
    # Separate error log file
    error_handler = logging.FileHandler(f'{log_dir}/etl-errors.log', mode='a', encoding='utf-8')
    error_handler.setLevel(logging.ERROR)
    error_handler.setFormatter(detailed_formatter)
    root_logger.addHandler(error_handler)
    
    # Performance log file
    perf_logger = logging.getLogger('performance')
    perf_handler = logging.FileHandler(f'{log_dir}/etl-performance.log', mode='a', encoding='utf-8')
    perf_handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
    perf_logger.addHandler(perf_handler)
    
    # Progress logger for clean screen output
    progress_logger = logging.getLogger('progress')
    progress_handler = logging.StreamHandler(sys.stdout)
    progress_handler.setLevel(logging.INFO)
    progress_handler.setFormatter(progress_formatter)
    progress_logger.addHandler(progress_handler)
    progress_logger.propagate = False  # Don't propagate to root logger
    perf_logger.setLevel(logging.INFO)
    
    # Reduce noise from external libraries
    logging.getLogger('urllib3').setLevel(logging.WARNING)
    logging.getLogger('requests').setLevel(logging.WARNING)
    logging.getLogger('google').setLevel(logging.WARNING)
    
    return logging.getLogger(__name__)

import os
logger = setup_logging() # importar setup loging de outro arquivo


@resilient_operation(
    operation_name="XBZ Product Extraction",
    max_attempts=3,
    min_wait=5.0,
    max_wait=30.0
)
def run_product_extraction(args):
    """Run the product extraction process with resilient error handling."""
    logger.info("Starting XBZ Product Extraction...")
    logger.info("=" * 50)
    start_time = time.time()
    
    try:
        # Ensure logs directory exists
        Path("logs").mkdir(exist_ok=True)
        
        # Initialize extractor with Google Drive settings
        upload_to_gdrive = not args.no_gdrive
        logger.info(f"Google Drive upload: {'enabled' if upload_to_gdrive else 'disabled'}")
        
        extractor = ProductExtractor(
            upload_to_gdrive=upload_to_gdrive
        )
        
        # Run extraction with retry logic built into extractor
        products = extractor.run_extraction(args.output)
        
        if not products:
            raise Exception("No products extracted from XBZ API")
        
        logger.info("=" * 50)
        logger.info("Product extraction completed successfully!")
        logger.info(f"Total products extracted: {len(products)}")
        
        if upload_to_gdrive:
            logger.info("Products uploaded to Google Drive!")
        else:
            logger.info("Products saved locally only (Google Drive upload disabled)")
        
        log_operation_metrics("Product Extraction", start_time, success=True)
        return True
        
    except Exception as e:
        logger.error(f"Product extraction failed: {e}")
        logger.error("\nPlease verify:")
        logger.error("1. Created a .env file with XBZ_API_TOKEN and XBZ_CNPJ")
        logger.error("2. Installed all dependencies: pip install -r requirements.txt")
        if not args.no_gdrive:
            logger.error("3. Set up Google Drive API credentials (see GOOGLE_DRIVE_SETUP.md)")
        logger.error("4. XBZ API is accessible and responding")
        
        log_operation_metrics("Product Extraction", start_time, success=False, error=e)
        raise  # Re-raise to trigger retry mechanism


@resilient_operation(
    operation_name="Shopify Product Loading",
    max_attempts=3,
    min_wait=10.0,
    max_wait=60.0
)
def run_shopify_loading(args):
    """Run the Shopify product loading process with resilient error handling."""
    logger.info("Starting Shopify Product Loading...")
    logger.info("=" * 50)
    start_time = time.time()
    
    try:
        # Initialize loader
        loader = ShopifyProductLoader()
        
        # Test Shopify connection first with retry built into client
        logger.info("Testing Shopify connection...")
        connection_test_attempts = 3
        connection_success = False
        
        for attempt in range(connection_test_attempts):
            try:
                if loader.shopify_client.test_connection():
                    connection_success = True
                    break
            except Exception as e:
                logger.warning(f"Connection test attempt {attempt + 1} failed: {e}")
                if attempt < connection_test_attempts - 1:
                    wait_time = 5 * (attempt + 1)
                    logger.info(f"Waiting {wait_time}s before retry...")
                    time.sleep(wait_time)
        
        if not connection_success:
            raise Exception("Failed to connect to Shopify after multiple attempts")
        
        logger.info("✅ Successfully connected to Shopify!")
        
        # Determine CSV file to use
        csv_path = args.csv_file
        if not csv_path:
            # Prefer stable pointer created during extraction in the same run
            latest_path = Path("data/output/products-latest.csv")
            if latest_path.exists():
                csv_path = str(latest_path)
                logger.info(f"Using latest CSV pointer: {csv_path}")
            else:
                # Fallback to most recent timestamped CSV file
                import glob
                csv_files = glob.glob("data/output/products-*.csv")
                if not csv_files:
                    raise Exception("No CSV files found in data/output/ - please run product extraction first")
                csv_path = max(csv_files, key=lambda x: Path(x).stat().st_mtime)
                logger.info(f"Using most recent CSV file: {csv_path}")
        
        # Verify CSV file exists and is readable
        if not Path(csv_path).exists():
            raise Exception(f"CSV file not found: {csv_path}")
        
        # Load products with built-in resilience
        logger.info(f"Loading products from: {csv_path}")
        logger.info(f"DEBUG: args.limit = {args.limit} (type: {type(args.limit)})")
        
        # Use CLI limit directly - no ENV fallback needed
        effective_limit = args.limit
        if effective_limit is not None and effective_limit > 0:
            logger.info(f"Limiting to {effective_limit} products for testing")
        else:
            logger.info("No limit provided; processing all products")

        summary = loader.load_products(csv_path, limit=effective_limit)
        
        # Validate results
        if not summary or 'execution' not in summary:
            raise Exception("Invalid summary returned from product loading")
        
        execution = summary['execution']
        
        logger.info("=" * 50)
        logger.info("Shopify product loading completed!")
        logger.info(f"📊 Loading Summary:")
        logger.info(f"  Transformation: {summary['transformation']['total_processed']} products processed")
        logger.info(f"  Processing: {execution['created']} created, {execution['updated']} updated, {execution.get('skipped', 0)} skipped")
        logger.info(f"  Execution: {execution['created']} created, {execution['updated']} updated")
        logger.info(f"  Collection assignments: {execution['collection_assignments']}")
        logger.info(f"  Errors: {len(execution['errors'])}")
        
        if execution['errors']:
            logger.warning(f"\n⚠️  {len(execution['errors'])} errors encountered:")
            for error in execution['errors'][:5]:  # Show first 5 errors
                logger.warning(f"  - {error}")
            if len(execution['errors']) > 5:
                logger.warning(f"  ... and {len(execution['errors']) - 5} more errors")
        
        # Consider partial success if some products were processed
        total_processed = execution['created'] + execution['updated']
        if total_processed == 0 and execution['errors']:
            raise Exception(f"No products processed successfully. First error: {execution['errors'][0]}")
        
        log_operation_metrics("Shopify Product Loading", start_time, success=True)
        return True
        
    except Exception as e:
        logger.error(f"Shopify product loading failed: {e}")
        logger.error("\nPlease verify:")
        logger.error("1. Created a .env file with SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN")
        logger.error("2. Valid Shopify API credentials and permissions")
        logger.error("3. Shopify API is accessible and responding")
        logger.error("4. CSV file exists and is properly formatted")
        
        log_operation_metrics("Shopify Product Loading", start_time, success=False, error=e)
        raise  # Re-raise to trigger retry mechanism


@resilient_operation(
    operation_name="Incremental Product Loading",
    max_attempts=3,
    min_wait=5.0,
    max_wait=30.0
)
def run_incremental_loading(args):
    """Run the incremental product loading process with resilient error handling."""
    logger.info("Starting Incremental Product Loading...")
    logger.info("=" * 50)
    start_time = time.time()
    
    try:
        # Import the incremental loader
        from etl.incremental_load import IncrementalProductLoader
        
        # Initialize incremental loader
        loader = IncrementalProductLoader()
        
        # Test Shopify connection first
        logger.info("Testing Shopify connection...")
        loader.shopify_client.get_products()  # Test connection
        logger.info("✅ Shopify connection successful")
        
        # Run incremental loading
        logger.info("Running incremental product loading...")
        summary = loader.load_incremental_products()
        
        # Log summary
        logger.info("Incremental loading completed!")
        logger.info(f"XBZ products: {summary['total_xbz']}")
        logger.info(f"Shopify products: {summary['total_shopify']}")
        logger.info(f"Missing products: {summary['missing']}")
        logger.info(f"Created: {summary['created']}")
        logger.info(f"Errors: {len(summary['errors'])}")
        logger.info(f"Duration: {summary['duration']:.2f}s")
        
        if summary['errors']:
            logger.warning(f"\n⚠️  {len(summary['errors'])} errors encountered:")
            for error in summary['errors'][:5]:  # Show first 5 errors
                logger.warning(f"  - {error}")
            if len(summary['errors']) > 5:
                logger.warning(f"  ... and {len(summary['errors']) - 5} more errors")
        
        # Consider partial success if some products were processed
        if summary['created'] == 0 and summary['errors']:
            raise Exception(f"No products created successfully. First error: {summary['errors'][0]}")
        
        log_operation_metrics("Incremental Product Loading", start_time, success=True)
        return True
        
    except Exception as e:
        logger.error(f"Incremental product loading failed: {e}")
        logger.error("\nPlease verify:")
        logger.error("1. Created a .env file with SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN")
        logger.error("2. Valid Shopify API credentials and permissions")
        logger.error("3. Shopify API is accessible and responding")
        logger.error("4. XBZ API is accessible and responding")
        
        log_operation_metrics("Incremental Product Loading", start_time, success=False, error=e)
        raise  # Re-raise to trigger retry mechanism


def main():
    """Main ETL process entry point."""
    parser = argparse.ArgumentParser(
        description='XBZ ETL Process - Extract products, transform, and load to Shopify',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python main.py                                    # Run all ETL processes (auto-timestamped filename)
  python main.py --no-gdrive                       # Run without Google Drive upload
  python main.py --output "data/output/my.csv"     # Use custom output file (no timestamp)
  python main.py --shopify                          # Load products to Shopify
  python main.py --shopify --csv-file "data/output/products.csv"  # Load specific CSV to Shopify
  python main.py --shopify --limit 5               # Load only 5 products to Shopify
  python main.py --incremental                     # Run incremental load (only create missing products)
  python main.py --incremental --limit 100         # Incremental load with limit
        """
    )
    
    # Product extraction arguments
    parser.add_argument('--no-gdrive', action='store_true', 
                       help='Disable Google Drive upload (only save to local CSV)')
    parser.add_argument('--output', default=None,
                       help='Output CSV file path (default: auto-generated with timestamp)')
    
    # Shopify loading arguments
    parser.add_argument('--shopify', action='store_true',
                       help='Load products to Shopify')
    parser.add_argument('--csv-file', default=None,
                       help='CSV file to load to Shopify (default: use most recent)')
    parser.add_argument('--limit', type=int, default=None,
                       help='Limit number of products to process (for testing)')
    
    # Incremental loading arguments
    parser.add_argument('--incremental', action='store_true',
                       help='Run incremental load (only create missing products, no updates)')
    
    # Process selection arguments
    parser.add_argument('--skip-products', action='store_true',
                       help='Skip product extraction (for future use)')
    parser.add_argument('--skip-shopify', action='store_true',
                       help='Skip Shopify loading')
    
    args = parser.parse_args()
    
    try:
        # Ensure logs directory exists
        Path("logs").mkdir(exist_ok=True)
        
        # Start health server for monitoring
        logger.info("Starting health monitoring server...")
        start_health_server(port=8000)
        
        # Create uptime tracking file
        Path('/tmp/app_start_time').write_text(str(time.time()))
        
        logger.info("XBZ ETL Process Starting...")
        logger.info("=" * 60)
        logger.info("Available processes:")
        logger.info("✓ Product extraction from XBZ API")
        logger.info("✓ CSV export")
        logger.info("✓ Google Drive upload")
        logger.info("✓ Shopify product loading (with AI classification)")
        logger.info("=" * 60)
        
        # Log environment info for debugging
        logger.info(f"Environment: {os.getenv('ENV', 'development')}")
        logger.info(f"Python path: {os.getenv('PYTHONPATH', 'default')}")
        logger.info(f"Log level: {os.getenv('LOG_LEVEL', 'INFO')}")
        
        overall_start_time = time.time()
        success = True
        operations_completed = []
        
        # Run product extraction (unless skipped)
        if not args.skip_products:
            try:
                success = run_product_extraction(args)
                operations_completed.append("Product Extraction")
                logger.info("✅ Product extraction completed successfully")
            except Exception as e:
                logger.error(f"\n❌ ETL process failed at product extraction: {e}")
                success = False
                # Don't exit immediately, log the error and continue based on args
        else:
            logger.info("Skipping product extraction (--skip-products flag used)")
        
        # Run Shopify loading (if requested and not skipped)
        if args.shopify and not args.skip_shopify:
            if success or not args.skip_products:  # Allow Shopify loading even if extraction failed, if we have existing CSV
                try:
                    shopify_success = run_shopify_loading(args)
                    operations_completed.append("Shopify Loading")
                    logger.info("✅ Shopify loading completed successfully")
                    success = success and shopify_success
                except Exception as e:
                    logger.error(f"\n❌ ETL process failed at Shopify loading: {e}")
                    success = False
            else:
                logger.info("Skipping Shopify loading due to previous failures")
        elif args.skip_shopify:
            logger.info("Skipping Shopify loading (--skip-shopify flag used)")
        elif not args.shopify:
            logger.info("Shopify loading not requested (use --shopify to enable)")
        
        # Run incremental loading (if requested)
        if args.incremental:
            try:
                incremental_success = run_incremental_loading(args)
                operations_completed.append("Incremental Loading")
                logger.info("✅ Incremental loading completed successfully")
                success = success and incremental_success
            except Exception as e:
                logger.error(f"\n❌ ETL process failed at incremental loading: {e}")
                success = False
        
        # Final status reporting
        total_duration = time.time() - overall_start_time
        logger.info("\n" + "=" * 60)
        
        # Log performance metrics
        perf_logger = logging.getLogger('performance')
        perf_logger.info(f"ETL_RUN,success={success},duration={total_duration:.2f},operations={len(operations_completed)}")
        
        if success:
            logger.info("✅ All ETL processes completed successfully!")
            logger.info(f"Operations completed: {', '.join(operations_completed)}")
            logger.info(f"Total duration: {total_duration:.2f} seconds")
            
            # Log success metrics
            perf_logger.info(f"SUCCESS,{','.join(operations_completed)},{total_duration:.2f}")
        else:
            logger.error("❌ ETL process completed with errors")
            logger.error(f"Operations attempted: {', '.join(operations_completed) if operations_completed else 'None'}")
            logger.error(f"Total duration: {total_duration:.2f} seconds")
            
            # Log failure metrics
            perf_logger.info(f"FAILURE,{','.join(operations_completed) if operations_completed else 'None'},{total_duration:.2f}")
            
            # Exit with error code for fly.io to detect failure
            sys.exit(1)
    
    except KeyboardInterrupt:
        logger.warning("ETL process interrupted by user")
        sys.exit(130)  # Standard exit code for SIGINT
        
    except Exception as e:
        logger.error(f"Unexpected error in main ETL process: {e}")
        import traceback
        logger.error(f"Full traceback: {traceback.format_exc()}")
        sys.exit(1)


if __name__ == "__main__":
    main()
