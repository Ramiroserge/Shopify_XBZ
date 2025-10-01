"""
Incremental Product Loader

This module handles incremental product loading from XBZ to Shopify.
It only creates NEW products that don't exist in Shopify yet.
No updates are performed - only creation of missing products.

Key optimizations:
- Only transforms products that need to be created
- Skips existing products entirely
- Much faster than full sync
"""

import logging
import time
from typing import Dict, List, Optional, Any, Set
from datetime import datetime

from shopify.shopify_client import ShopifyGraphQLClient
from etl.product_transformer import ProductTransformer
from etl.product_extractor import ProductExtractor

logger = logging.getLogger(__name__)


class IncrementalProductLoader:
    """
    Handles incremental product loading - only creates missing products.
    """
    
    def __init__(self):
        """Initialize the incremental loader."""
        # Initialize clients
        self.shopify_client = ShopifyGraphQLClient()
        self.transformer = ProductTransformer()
        self.extractor = ProductExtractor()
        
        # Initialize the main product loader for creation logic
        from etl.product_loader import ShopifyProductLoader
        self.shopify_loader = ShopifyProductLoader()
        
        # Data storage
        self.existing_products = {}  # unique_code -> product_data
        self.existing_products_by_sku = {}  # sku -> product_data
        self.xbz_products = {}  # codigo_composto -> raw_xbz_data
        self.missing_products = []  # Products to create
        
        # Progress tracking
        self.progress_logger = logging.getLogger('progress')
        
        logger.info("Incremental Product Loader initialized")
    
    def load_incremental_products(self) -> Dict[str, Any]:
        """
        Main method to perform incremental product loading.
        
        Returns:
            Summary of incremental loading results
        """
        start_time = time.time()
        
        try:
            # Step 1: Fetch existing Shopify products
            logger.info("Step 1: Fetching existing Shopify products...")
            self.progress_logger.info("🔍 Fetching existing Shopify products...")
            self._fetch_existing_shopify_products()
            
            # Step 2: Fetch XBZ products
            logger.info("Step 2: Fetching XBZ products...")
            self.progress_logger.info("📥 Fetching XBZ products...")
            self._fetch_xbz_products()
            
            # Step 3: Identify missing products
            logger.info("Step 3: Identifying missing products...")
            self.progress_logger.info("🔍 Comparing products to find missing ones...")
            missing_count = self._identify_missing_products()
            
            if missing_count == 0:
                self.progress_logger.info("✅ No missing products found! All products are up to date.")
                return {
                    'total_xbz': len(self.xbz_products),
                    'total_shopify': len(self.existing_products),
                    'missing': 0,
                    'created': 0,
                    'errors': [],
                    'duration': time.time() - start_time
                }
            
            # Step 4: Transform only missing products (optimization!)
            logger.info(f"Step 4: Transforming {missing_count} missing products...")
            self.progress_logger.info(f"🔄 Transforming {missing_count} missing products...")
            transformed_products = self._transform_missing_products()
            
            # Step 5: Create missing products
            logger.info(f"Step 5: Creating {len(transformed_products)} missing products...")
            self.progress_logger.info(f"🚀 Creating {len(transformed_products)} missing products...")
            creation_results = self._create_missing_products(transformed_products)
            
            # Final summary
            duration = time.time() - start_time
            self._log_final_summary(creation_results, duration)
            
            return {
                'total_xbz': len(self.xbz_products),
                'total_shopify': len(self.existing_products),
                'missing': missing_count,
                'transformed': len(transformed_products),
                'created': creation_results['created'],
                'errors': creation_results['errors'],
                'duration': duration
            }
            
        except Exception as e:
            logger.error(f"Incremental loading failed: {e}")
            self.progress_logger.error(f"❌ Incremental loading failed: {e}")
            raise
    
    def _fetch_existing_shopify_products(self):
        """Fetch all existing products from Shopify."""
        try:
            # Get all products from Shopify
            all_products = self.shopify_client.get_all_products()
            
            for product in all_products:
                # Index by SKU only
                sku = None
                if 'variants' in product and 'edges' in product['variants']:
                    variants = product['variants']['edges']
                    if variants:
                        sku = variants[0]['node'].get('sku')
                
                # Store product data by SKU
                if sku:
                    self.existing_products_by_sku[sku] = product
                    # Also store in existing_products for summary reporting
                    self.existing_products[sku] = product
            
            logger.info(f"Fetched {len(all_products)} total Shopify products")
            logger.info(f"Indexed {len(self.existing_products_by_sku)} by SKU")
            
            # Debug: Log sample SKUs
            sample_skus = list(self.existing_products_by_sku.keys())[:5]
            logger.debug(f"Sample SKUs: {sample_skus}")
            
            self.progress_logger.info(f"✅ Found {len(all_products):,} total Shopify products")
            
        except Exception as e:
            logger.error(f"Error fetching Shopify products: {e}")
            raise
    
    def _fetch_xbz_products(self):
        """Fetch products from XBZ API."""
        try:
            # Use the existing extractor to get XBZ products
            products_data = self.extractor.extract_products()
            
            if products_data:
                total_xbz = len(products_data)
                products_with_codigo_composto = 0
                
                for product in products_data:
                    codigo_composto = product.get('CodigoComposto')
                    
                    if codigo_composto:
                        self.xbz_products[codigo_composto] = product
                        products_with_codigo_composto += 1
                
                logger.info(f"Fetched {total_xbz} total XBZ products")
                logger.info(f"Products with CodigoComposto: {products_with_codigo_composto}")
                logger.info(f"Indexed {len(self.xbz_products)} XBZ products by CodigoComposto")
                
                # Debug: Log sample CodigoComposto values
                sample_codigo_composto = list(self.xbz_products.keys())[:5]
                logger.debug(f"Sample CodigoComposto: {sample_codigo_composto}")
                
                self.progress_logger.info(f"✅ Found {total_xbz:,} total XBZ products")
            
        except Exception as e:
            logger.error(f"Error fetching XBZ products: {e}")
            raise
    
    def _identify_missing_products(self) -> int:
        """Identify products that exist in XBZ but not in Shopify."""
        missing_count = 0
        found_by_sku = 0
        
        logger.info(f"Starting comparison: {len(self.xbz_products)} XBZ products vs {len(self.existing_products_by_sku)} Shopify products (SKU)")
        
        for codigo_composto, xbz_product in self.xbz_products.items():
            # Check if product exists in Shopify by SKU (CodigoComposto)
            if codigo_composto in self.existing_products_by_sku:
                found_by_sku += 1
                continue
            
            # Product is missing - add to list
            self.missing_products.append(xbz_product)
            missing_count += 1
            
            # Debug: Log first few missing products
            if missing_count <= 5:
                logger.debug(f"Missing product: CodigoComposto='{codigo_composto}', Title='{xbz_product.get('Nome', 'Unknown')}'")
        
        logger.info(f"Comparison results:")
        logger.info(f"  Found by SKU: {found_by_sku}")
        logger.info(f"  Missing products: {missing_count}")
        logger.info(f"Identified {missing_count} missing products")
        self.progress_logger.info(f"🔍 Found {missing_count:,} missing products to create")
        
        return missing_count
    
    def _transform_missing_products(self) -> List[Dict[str, Any]]:
        """
        Transform only the missing products (optimization!).
        This is much faster than transforming all XBZ products.
        """
        transformed_products = []
        
        for i, product in enumerate(self.missing_products):
            try:
                # Transform individual product
                transformed = self.transformer.transform_product(product)
                if transformed:
                    transformed_products.append(transformed)
                
                # Progress update every 50 products
                if (i + 1) % 50 == 0:
                    self.progress_logger.info(f"🔄 Transformed {i + 1}/{len(self.missing_products)} products...")
                    
            except Exception as e:
                logger.error(f"Error transforming product {product.get('CodigoComposto', 'Unknown')}: {e}")
                continue
        
        logger.info(f"Transformed {len(transformed_products)} out of {len(self.missing_products)} missing products")
        self.progress_logger.info(f"✅ Transformed {len(transformed_products):,} products successfully")
        
        return transformed_products
    
    def _create_missing_products(self, transformed_products: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Create the missing products using the existing product creation logic.
        """
        results = {
            'created': 0,
            'collection_assignments': 0,
            'published': 0,
            'errors': []
        }
        
        total_products = len(transformed_products)
        start_time = time.time()
        last_progress_time = start_time
        
        for i, product in enumerate(transformed_products):
            try:
                # Use the existing product creation logic
                create_result = self._create_product_complete(product)
                
                if create_result['success']:
                    results['created'] += 1
                    results['collection_assignments'] += create_result.get('collection_assignments', 0)
                    results['published'] += create_result.get('published', 0)
                else:
                    results['errors'].extend(create_result.get('errors', []))
                
                # Progress display every 25 products or every 15 seconds
                current_time = time.time()
                should_show_progress = (
                    (i + 1) % 25 == 0 or  # Every 25 products
                    (current_time - last_progress_time) >= 15 or  # Every 15 seconds
                    (i + 1) == total_products  # Final update
                )
                
                if should_show_progress:
                    elapsed_time = current_time - start_time
                    progress_percent = ((i + 1) / total_products) * 100
                    
                    # Calculate ETA
                    if i > 0:
                        avg_time_per_product = elapsed_time / (i + 1)
                        remaining_products = total_products - (i + 1)
                        eta_seconds = remaining_products * avg_time_per_product
                        eta_str = f"ETA: {int(eta_seconds//60)}m {int(eta_seconds%60)}s"
                    else:
                        eta_str = "ETA: calculating..."
                    
                    self.progress_logger.info(
                        f"🚀 Creating: {i + 1:,}/{total_products:,} "
                        f"({progress_percent:.1f}%) | "
                        f"✅ {results['created']:,} created | "
                        f"⚠️ {len(results['errors'])} errors | "
                        f"{eta_str}"
                    )
                    last_progress_time = current_time
                    
            except Exception as e:
                logger.error(f"Error creating product {product.get('title')}: {e}")
                results['errors'].append(str(e))
        
        return results
    
    def _create_product_complete(self, product: Dict[str, Any]) -> Dict[str, Any]:
        """
        Create a complete product with all fields and collection assignment.
        This reuses the existing product creation logic from ShopifyProductLoader.
        """
        result = {
            'success': False,
            'collection_assignments': 0,
            'published': 0,
            'errors': []
        }
        
        try:
            # Use the existing loader instance to reuse the creation logic
            # This ensures we have the same collection mappings and initialization
            create_result = self.shopify_loader._create_product_complete(product)
            
            # Copy results
            result.update(create_result)
            
        except Exception as e:
            logger.error(f"Error in product creation: {e}")
            result['errors'].append(str(e))
        
        return result
    
    def _log_final_summary(self, creation_results: Dict[str, Any], duration: float):
        """Log the final summary of incremental loading."""
        self.progress_logger.info("")
        self.progress_logger.info("🎉 Incremental loading completed!")
        self.progress_logger.info(f"📊 Summary:")
        self.progress_logger.info(f"   📥 XBZ products: {len(self.xbz_products):,}")
        self.progress_logger.info(f"   🏪 Shopify products: {len(self.existing_products):,}")
        self.progress_logger.info(f"   🔍 Missing products: {len(self.missing_products):,}")
        self.progress_logger.info(f"   ✅ Created: {creation_results['created']:,}")
        self.progress_logger.info(f"   📁 Collection assignments: {creation_results['collection_assignments']:,}")
        self.progress_logger.info(f"   🌐 Published: {creation_results['published']:,}")
        self.progress_logger.info(f"   ⚠️ Errors: {len(creation_results['errors'])}")
        self.progress_logger.info(f"   ⏱️ Duration: {int(duration//60)}m {int(duration%60)}s")
        self.progress_logger.info("")
        
        # Also log to file
        logger.info("Incremental loading completed!")
        logger.info(f"XBZ products: {len(self.xbz_products)}")
        logger.info(f"Shopify products: {len(self.existing_products)}")
        logger.info(f"Missing products: {len(self.missing_products)}")
        logger.info(f"Created: {creation_results['created']}")
        logger.info(f"Collection assignments: {creation_results['collection_assignments']}")
        logger.info(f"Published: {creation_results['published']}")
        logger.info(f"Errors: {len(creation_results['errors'])}")
        logger.info(f"Duration: {duration:.2f}s")
