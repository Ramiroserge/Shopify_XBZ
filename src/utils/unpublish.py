"""
Unpublish Products with Zero Inventory

This script finds all products with inventory quantity = 0 and unpublishes them
from the Online Store sales channel.
"""

import os
import sys
import logging
from typing import List, Dict, Any
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent.parent
sys.path.insert(0, str(project_root))

from src.shopify.shopify_client import ShopifyGraphQLClient

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


class ProductUnpublisher:
    """Handles unpublishing products with zero inventory."""
    
    def __init__(self):
        """Initialize with Shopify client."""
        self.shopify_client = ShopifyGraphQLClient()
        self.online_store_publication_id = None
    
    def get_online_store_publication_id(self) -> str:
        """Get the Online Store publication/sales channel ID."""
        query = """
        {
            publications(first: 10) {
                edges {
                    node {
                        id
                        name
                    }
                }
            }
        }
        """
        
        try:
            response = self.shopify_client._make_request(query, {})
            publications = response.get('data', {}).get('publications', {}).get('edges', [])
            
            # Find Online Store publication
            for pub in publications:
                node = pub.get('node', {})
                if 'Online Store' in node.get('name', ''):
                    pub_id = node.get('id')
                    logger.info(f"Found Online Store publication ID: {pub_id}")
                    return pub_id
            
            raise ValueError("Could not find 'Online Store' publication")
            
        except Exception as e:
            logger.error(f"Error getting publication ID: {e}")
            raise
    
    def get_products_with_zero_inventory(self) -> List[Dict[str, Any]]:
        """Fetch all products with inventory quantity = 0."""
        logger.info("Fetching products with zero inventory...")
        
        products_to_unpublish = []
        cursor = None
        page = 0
        
        while True:
            page += 1
            after_clause = f', after: "{cursor}"' if cursor else ''
            
            query = f"""
            {{
                products(first: 50{after_clause}) {{
                    pageInfo {{
                        hasNextPage
                        endCursor
                    }}
                    edges {{
                        node {{
                            id
                            title
                            status
                            variants(first: 100) {{
                                edges {{
                                    node {{
                                        id
                                        sku
                                        inventoryQuantity
                                    }}
                                }}
                            }}
                            publishedOnPublication(publicationId: "{self.online_store_publication_id}")
                        }}
                    }}
                }}
            }}
            """
            
            try:
                response = self.shopify_client._make_request(query, {})
                data = response.get('data', {}).get('products', {})
                edges = data.get('edges', [])
                
                logger.info(f"Processing page {page} ({len(edges)} products)...")
                
                for edge in edges:
                    product = edge.get('node', {})
                    product_id = product.get('id')
                    product_title = product.get('title')
                    product_status = product.get('status')
                    
                    # Check if published on Online Store (returns Boolean directly)
                    is_published = product.get('publishedOnPublication', False)
                    
                    # Get all variants and their inventory
                    variants = product.get('variants', {}).get('edges', [])
                    
                    # Check if ALL variants have zero inventory
                    all_zero = True
                    total_inventory = 0
                    
                    for variant_edge in variants:
                        variant = variant_edge.get('node', {})
                        inventory = variant.get('inventoryQuantity', 0)
                        total_inventory += inventory
                        if inventory > 0:
                            all_zero = False
                            break
                    
                    # If all variants have zero inventory and product is published, mark for unpublishing
                    if all_zero and is_published and product_status == 'ACTIVE':
                        products_to_unpublish.append({
                            'id': product_id,
                            'title': product_title,
                            'total_inventory': total_inventory
                        })
                        logger.debug(f"  ✓ Found: {product_title} (inventory: {total_inventory})")
                
                # Check if there are more pages
                page_info = data.get('pageInfo', {})
                if not page_info.get('hasNextPage'):
                    break
                
                cursor = page_info.get('endCursor')
                
            except Exception as e:
                logger.error(f"Error fetching products on page {page}: {e}")
                break
        
        logger.info(f"Found {len(products_to_unpublish)} products with zero inventory to unpublish")
        return products_to_unpublish
    
    def unpublish_product(self, product_id: str, product_title: str) -> bool:
        """Unpublish a product from Online Store."""
        mutation = """
        mutation productUnpublish($input: ProductUnpublishInput!) {
            productUnpublish(input: $input) {
                product {
                    id
                    title
                }
                userErrors {
                    field
                    message
                }
            }
        }
        """
        
        variables = {
            "input": {
                "id": product_id,
                "productPublications": [{
                    "publicationId": self.online_store_publication_id
                }]
            }
        }
        
        try:
            response = self.shopify_client._make_request(mutation, variables)
            user_errors = response.get('data', {}).get('productUnpublish', {}).get('userErrors', [])
            
            if user_errors:
                logger.error(f"Error unpublishing {product_title}: {user_errors}")
                return False
            
            logger.info(f"  ✓ Unpublished: {product_title}")
            return True
            
        except Exception as e:
            logger.error(f"Error unpublishing {product_title}: {e}")
            return False
    
    def run(self, dry_run: bool = False):
        """
        Main execution method.
        
        Args:
            dry_run: If True, only show what would be unpublished without actually doing it
        """
        logger.info("=" * 70)
        logger.info("Starting Product Unpublisher")
        logger.info("=" * 70)
        
        if dry_run:
            logger.info("🔍 DRY RUN MODE - No changes will be made")
        
        # Step 1: Get Online Store publication ID
        self.online_store_publication_id = self.get_online_store_publication_id()
        
        # Step 2: Find products with zero inventory
        products = self.get_products_with_zero_inventory()
        
        if not products:
            logger.info("✅ No products found with zero inventory. Nothing to do!")
            return
        
        # Step 3: Unpublish products
        logger.info(f"\n{'[DRY RUN] ' if dry_run else ''}Unpublishing {len(products)} products...")
        
        success_count = 0
        error_count = 0
        
        for i, product in enumerate(products, 1):
            logger.info(f"\n[{i}/{len(products)}] Processing: {product['title']}")
            
            if dry_run:
                logger.info(f"  [DRY RUN] Would unpublish: {product['title']}")
                success_count += 1
            else:
                if self.unpublish_product(product['id'], product['title']):
                    success_count += 1
                else:
                    error_count += 1
        
        # Summary
        logger.info("\n" + "=" * 70)
        logger.info("SUMMARY")
        logger.info("=" * 70)
        logger.info(f"Total products processed: {len(products)}")
        logger.info(f"{'Would unpublish' if dry_run else 'Successfully unpublished'}: {success_count}")
        if not dry_run:
            logger.info(f"Errors: {error_count}")
        logger.info("=" * 70)


def main():
    """Main entry point."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Unpublish products with zero inventory from Online Store'
    )
    parser.add_argument(
        '--dry-run',
        action='store_true',
        help='Show what would be unpublished without actually doing it'
    )
    
    args = parser.parse_args()
    
    try:
        unpublisher = ProductUnpublisher()
        unpublisher.run(dry_run=args.dry_run)
    except Exception as e:
        logger.error(f"Fatal error: {e}", exc_info=True)
        sys.exit(1)


if __name__ == '__main__':
    main()

