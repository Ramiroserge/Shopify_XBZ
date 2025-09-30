"""
Shopify Product Loader

This module handles loading products from XBZ to Shopify, including:
- Fetching existing products and collections
- Comparing products using universal_product_id
- Updating existing products or creating new ones
- AI-powered collection assignment
"""

import json
import logging
from typing import Dict, List, Optional, Any, Tuple
from difflib import SequenceMatcher
import unicodedata
import re
from datetime import datetime
import os
from dotenv import load_dotenv

from shopify.shopify_client import ShopifyGraphQLClient
from etl.product_transformer import ProductTransformer

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ShopifyProductLoader:
    """Handles loading products from XBZ to Shopify."""
    
    def __init__(self):
        """Initialize the product loader."""
        load_dotenv()
        
        # Initialize clients
        self.shopify_client = ShopifyGraphQLClient()
        self.transformer = ProductTransformer()
        
        # Data storage
        self.existing_products = {}
        self.existing_collections = {}
        self.collection_alias_map = {}
        self.products_to_create = []
        self.products_to_update = []
        self.collection_assignments = {}
        self.created_product_ids = {}  # Map unique_code -> shopify_product_id
        self.existing_products_by_sku = {}
        self.resolved_product_ids = {}  # Map unique_code -> product_id for created/updated products
        self.collections_by_id = {}  # Map collection_id -> collection data
        self.unique_code_to_sku = {}  # Map unique_code -> SKU for fallback ID resolution
        self.processed_product_ids = set()  # Track product IDs processed in this run to avoid duplicates
        
        # Cache for location ID
        self._location_id = None
        self._online_store_publication_id = None
        
        logger.info("Shopify Product Loader initialized")
    
    
    def fetch_existing_data(self) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        """
        Fetch all existing products and collections from Shopify.
        
        Returns:
            Tuple of (products_dict, collections_dict)
        """
        logger.info("Fetching existing data from Shopify...")
        
        try:
            # Fetch all products
            products = self.shopify_client.get_all_products()
            logger.info(f"Fetched {len(products)} existing products")
            
            # Fetch all collections
            collections = self.shopify_client.get_all_collections()
            logger.info(f"Fetched {len(collections)} existing collections")
            
            # Log all collection names and handles (debug only to reduce noise)
            if logger.isEnabledFor(logging.DEBUG):
                logger.debug("=== AVAILABLE COLLECTIONS ===")
                for collection in collections:
                    logger.debug(f"  - '{collection.get('title', 'Unknown')}' (handle: '{collection.get('handle', 'unknown')}')")
                logger.debug("=== END COLLECTIONS LIST ===")
            
            # Convert to dictionaries for easy lookup
            products_dict = {}
            collections_dict = {}
            collections_by_id = {}
            
            # Index products by unique_code (from dedicated metafield fields or edges)
            for product in products:
                # Prefer direct metafield fields added to the query
                direct_mf = (product.get('mf_unique_code') or {}).get('value') if isinstance(product.get('mf_unique_code'), dict) else None
                unique_code = self._normalize_unique_code(direct_mf) or self._extract_unique_code_from_product(product)
                if unique_code:
                    products_dict[unique_code] = product
                else:
                    logger.debug(f"Product {product.get('title', 'Unknown')} has no unique_code")

            # Index products by primary variant SKU as a safety fallback
            sku_map = {}
            for product in products:
                sku = self._extract_sku_from_product(product)
                if sku:
                    sku_map[sku] = product
            
            # Index collections by handle
            for collection in collections:
                collections_dict[collection['handle']] = collection
                collections_by_id[collection['id']] = collection

            # Build alias index for fuzzy matching (handle/title variants)
            self._build_collection_indexes(collections)
            
            self.existing_products = products_dict
            self.existing_collections = collections_dict
            self.collections_by_id = collections_by_id
            self.existing_products_by_sku = sku_map
            
            logger.info(f"Indexed {len(products_dict)} products with unique codes")
            logger.info(f"Indexed {len(collections_dict)} collections")
            
            return products_dict, collections_dict
            
        except Exception as e:
            logger.error(f"Error fetching existing data: {e}")
            raise

    def _normalize_unique_code(self, code: Optional[str]) -> Optional[str]:
        """
        Normalize unique codes for consistent comparisons (strip and uppercase).
        """
        if code is None:
            return None
        try:
            return str(code).strip().upper()
        except Exception:
            return None

    def _normalize_text(self, text: str) -> str:
        """
        Normalize text by lowercasing, removing accents, and simplifying separators.
        """
        if not text:
            return ""
        # Lowercase
        text = text.strip().lower()
        # Remove accents
        text = ''.join(
            c for c in unicodedata.normalize('NFD', text)
            if unicodedata.category(c) != 'Mn'
        )
        # Replace non-alphanum with hyphen
        text = re.sub(r'[^a-z0-9]+', '-', text)
        # Collapse hyphens
        text = re.sub(r'-+', '-', text).strip('-')
        return text

    def _generate_aliases_for_collection(self, handle: str, title: str) -> List[str]:
        """
        Generate likely alias keys for a collection using handle and title variants.
        """
        aliases = set()
        for raw in [handle or "", title or ""]:
            norm = self._normalize_text(raw)
            if not norm:
                continue
            aliases.add(norm)
            # Singular form heuristic: remove trailing 's'
            if norm.endswith('s') and len(norm) > 1:
                aliases.add(norm[:-1])
            # Compact form without dashes
            aliases.add(norm.replace('-', ''))
        return list(aliases)

    def _build_collection_indexes(self, collections: List[Dict[str, Any]]) -> None:
        """
        Build maps to support fuzzy lookup of collections by various name variations.
        - self.collection_alias_map: normalized alias -> canonical handle
        """
        alias_map: Dict[str, str] = {}
        for c in collections:
            handle = c.get('handle', '') or ''
            title = c.get('title', '') or ''
            canonical_handle = handle
            for alias in self._generate_aliases_for_collection(handle, title):
                # Prefer first seen; do not overwrite an existing alias mapping
                alias_map.setdefault(alias, canonical_handle)
        self.collection_alias_map = alias_map
        logger.info(f"Built collection alias index with {len(self.collection_alias_map)} aliases")

    def _find_best_collection_handle(self, query_handle: str) -> Optional[str]:
        """
        Resolve a possibly inexact collection handle to a real Shopify collection handle.
        Tries exact match, alias map, then fuzzy similarity against known aliases.
        """
        if not query_handle:
            return None
        # 1) Exact handle
        if query_handle in self.existing_collections:
            return query_handle
        # 2) Normalized alias lookup
        norm = self._normalize_text(query_handle)
        if norm in self.collection_alias_map:
            return self.collection_alias_map[norm]
        # 3) Fuzzy: find closest alias above threshold
        best_score = 0.0
        best_handle = None
        for alias, canonical in self.collection_alias_map.items():
            score = SequenceMatcher(None, norm, alias).ratio()
            # Boost substring containment
            if norm and alias and (norm in alias or alias in norm):
                score = max(score, 0.85)
            if score > best_score:
                best_score = score
                best_handle = canonical
        if best_score >= 0.7:
            logger.debug(f"Fuzzy matched collection '{query_handle}' -> '{best_handle}' (score={best_score:.2f})")
            return best_handle
        logger.debug(f"No suitable collection match found for '{query_handle}' (best_score={best_score:.2f})")
        return None
    
    def _extract_unique_code_from_product(self, product: Dict[str, Any]) -> Optional[str]:
        """
        Extract unique_code from product metafields.
        
        Args:
            product: Shopify product data
            
        Returns:
            Unique product code (CodigoXbz) or None
        """
        try:
            metafields = product.get('metafields', {}).get('edges', [])
            for edge in metafields:
                metafield = edge['node']
                if (metafield.get('namespace') == 'product' and 
                    metafield.get('key') == 'unique_code'):
                    return self._normalize_unique_code(metafield.get('value'))
            return None
        except Exception as e:
            logger.debug(f"Error extracting unique code: {e}")
            return None

    def _extract_sku_from_product(self, product: Dict[str, Any]) -> Optional[str]:
        try:
            edges = product.get('variants', {}).get('edges', [])
            if not edges:
                return None
            node = edges[0].get('node', {})
            sku = node.get('sku')
            return str(sku).strip().upper() if sku else None
        except Exception:
            return None

    def _extract_sku_from_transformed(self, product: Dict[str, Any]) -> Optional[str]:
        """
        Extract SKU from our transformed product structure (not Shopify GraphQL shape).
        """
        try:
            variants = product.get('variants') or []
            if not variants:
                return None
            sku = variants[0].get('sku')
            return str(sku).strip().upper() if sku else None
        except Exception:
            return None
    
    
    def compare_products(self, xbz_product: Dict[str, Any], shopify_product: Dict[str, Any]) -> bool:
        """
        Compare XBZ product with existing Shopify product to determine if update is needed.
        Compares: name, description, vendor, type, tags, price, weight, available quantity, collections.
        
        Args:
            xbz_product: Transformed XBZ product
            shopify_product: Existing Shopify product
            
        Returns:
            True if product needs updating, False if up to date
        """
        try:
            product_title = xbz_product.get('title', 'Unknown')
            logger.debug(f"Comparing product: {product_title}")
            differences = []
            
            # 1. Compare NAME (title)
            xbz_title = xbz_product.get('title', '').strip()
            shopify_title = shopify_product.get('title', '').strip()
            if xbz_title != shopify_title:
                differences.append(f"title: '{shopify_title}' → '{xbz_title}'")
            
            # 2. Compare DESCRIPTION
            xbz_description = xbz_product.get('descriptionHtml', '').strip()
            shopify_description = shopify_product.get('descriptionHtml', '').strip()
            if xbz_description != shopify_description:
                differences.append(f"description: content differs")
            
            # 2b. Compare PICTURE URL (featured image)
            xbz_featured_image = xbz_product.get('featuredImage') or {}
            shopify_featured_image = shopify_product.get('featuredImage') or {}
            xbz_image_url = xbz_featured_image.get('originalSource', '').strip()
            shopify_image_url = shopify_featured_image.get('originalSource', '').strip()
            if xbz_image_url != shopify_image_url:
                differences.append(f"image: '{shopify_image_url}' → '{xbz_image_url}'")
            
            # 3. Compare VENDOR (Shopify display vendor should be WeMadan)
            xbz_vendor = "WeMadan"
            shopify_vendor = shopify_product.get('vendor', '').strip()
            if xbz_vendor != shopify_vendor:
                differences.append(f"vendor: '{shopify_vendor}' → '{xbz_vendor}'")

            # 3b. Compare STATUS (ensure ACTIVE)
            desired_status = (xbz_product.get('status') or 'ACTIVE').strip().upper()
            current_status = (shopify_product.get('status') or '').strip().upper()
            if desired_status and desired_status != current_status:
                differences.append(f"status: '{current_status}' → '{desired_status}'")
            
            # 4. Compare PRODUCT TYPE
            xbz_product_type = xbz_product.get('productType', '').strip()
            shopify_product_type = shopify_product.get('productType', '').strip()
            if xbz_product_type != shopify_product_type:
                differences.append(f"type: '{shopify_product_type}' → '{xbz_product_type}'")
            
            # 5. Compare TAGS
            xbz_tags_str = xbz_product.get('processing_metadata', {}).get('tags', '')
            xbz_tags = self._prepare_tags_for_shopify(xbz_tags_str)
            shopify_tags = shopify_product.get('tags', [])
            
            # Convert to sets for comparison (ignore order)
            xbz_tags_set = set(tag.strip().lower() for tag in xbz_tags if tag.strip())
            shopify_tags_set = set(tag.strip().lower() for tag in shopify_tags if tag.strip())
            
            if xbz_tags_set != shopify_tags_set:
                differences.append(f"tags: {shopify_tags_set} → {xbz_tags_set}")
            
            # 6. Compare COLLECTIONS
            xbz_collections = set(xbz_product.get('processing_metadata', {}).get('collection_handles', []))
            # Note: We'll need to get current collections from Shopify product - for now assume they might differ
            # This is complex to compare accurately, so we'll note if XBZ has collection assignments
            if xbz_collections:
                differences.append(f"collections: need to check assignment to {xbz_collections}")
            
            # Get variant data for price, weight, inventory comparison
            xbz_variant = xbz_product.get('variants', [{}])[0] if xbz_product.get('variants') else {}
            shopify_variants = shopify_product.get('variants', {}).get('edges', [])
            
            if shopify_variants and xbz_variant:
                shopify_variant = shopify_variants[0]['node']
                
                # 7. Compare PRICE
                xbz_price = str(xbz_variant.get('price', '0')).strip()
                shopify_price = str(shopify_variant.get('price', '0')).strip()
                if xbz_price != shopify_price:
                    differences.append(f"price: '{shopify_price}' → '{xbz_price}'")
                
                # 8. Compare SKU
                xbz_sku = str(xbz_variant.get('sku', '')).strip()
                shopify_sku = str(shopify_variant.get('sku', '')).strip()
                if xbz_sku != shopify_sku:
                    differences.append(f"sku: '{shopify_sku}' → '{xbz_sku}'")
                
                # 9. Compare WEIGHT
                xbz_weight = float(xbz_variant.get('weight', 0))
                shopify_weight = float(shopify_variant.get('weight', 0))
                if abs(xbz_weight - shopify_weight) > 0.01:  # Allow small floating point differences
                    differences.append(f"weight: {shopify_weight}g → {xbz_weight}g")
                
                # 10. Compare AVAILABLE QUANTITY
                xbz_inventory_data = xbz_variant.get('inventoryQuantities', [{}])
                xbz_inventory = int(xbz_inventory_data[0].get('availableQuantity', 0)) if xbz_inventory_data else 0
                shopify_inventory = int(shopify_variant.get('inventoryQuantity', 0))
                
                if xbz_inventory != shopify_inventory:
                    differences.append(f"inventory: {shopify_inventory} → {xbz_inventory}")
            
            # Determine if update is needed
            needs_update = len(differences) > 0
            
            if needs_update:
                logger.info(f"Product '{product_title}' needs update - {len(differences)} differences found:")
                for diff in differences:
                    logger.info(f"  • {diff}")
            else:
                logger.debug(f"Product '{product_title}' is up to date")
            
            return needs_update
            
        except Exception as e:
            logger.error(f"Error comparing products: {e}")
            import traceback
            logger.error(f"Comparison error traceback: {traceback.format_exc()}")
            return False  # Default to no update on error
    
    def create_product_mutation(self, product: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """
        Create GraphQL mutation for creating a new product (Step 1: Basic product info).
        
        Args:
            product: Product data
            
        Returns:
            Tuple of (mutation_string, input_data)
        """
        # Extract variant data for later use
        variant_data = product.get('variants', [{}])[0]
        
        mutation = """
        mutation productCreate($input: ProductInput!) {
            productCreate(input: $input) {
                product {
                    id
                    title
                    descriptionHtml
                    productType
                    status
                    featuredImage { id url }
                    variants(first: 5) {
                        edges { node { id title price sku } }
                    }
                }
                userErrors { field message }
            }
        }
        """
        
        # Build input data for basic product creation (Step 1) - NO VARIANTS
        input_data = {
            "title": product.get('title'),
            "descriptionHtml": product.get('descriptionHtml'),
            "productType": product.get('productType'),
            # Shopify display vendor
            "vendor": "WeMadan",
            "tags": self._prepare_tags_for_shopify(product.get('processing_metadata', {}).get('tags', '')),
            "status": product.get('status', 'ACTIVE'),
            "seo": {
                "title": product.get('title'),
                "description": f"{product.get('title')} - {product.get('productType', 'Product')}"
            },
            # IMPORTANT: No "variants" here - Shopify will create a default variant
            # NOTE: Options are defined automatically through optionValues in productVariantsBulkCreate
        }
        
        # Validate and clean input data
        input_data = self._validate_product_input(input_data)
        
        # Debug logging (verbose payload)
        if logger.isEnabledFor(logging.DEBUG):
            logger.debug(f"Product creation input data (Step 1): {json.dumps(input_data, indent=2)}")
        
        return mutation, input_data
    
    def attach_product_image_mutation(self, product_id: str, image_url: str) -> Tuple[str, Dict[str, Any]]:
        """
        Create GraphQL mutation for attaching an external image to a product.
        
        Args:
            product_id: Shopify product ID
            image_url: External image URL
            
        Returns:
            Tuple of (mutation_string, variables)
        """
        # Validate and clean the image URL
        if not image_url or not isinstance(image_url, str):
            raise ValueError(f"Invalid image URL: {image_url}")
        
        # Ensure URL is properly formatted
        image_url = image_url.strip()
        if not (image_url.startswith('http://') or image_url.startswith('https://')):
            raise ValueError(f"Image URL must start with http:// or https://: {image_url}")
        
        # Check for supported image formats
        supported_formats = ['.jpg', '.jpeg', '.png', '.gif', '.webp']
        if not any(image_url.lower().endswith(fmt) for fmt in supported_formats):
            logger.warning(f"Image URL may not be a supported format: {image_url}")
        
        mutation = """
        mutation productCreateMedia($productId: ID!, $media: [CreateMediaInput!]!) {
            productCreateMedia(productId: $productId, media: $media) {
                media {
                    mediaContentType
                    status
                    ... on MediaImage {
                        id
                        image {
                            id
                            url
                        }
                    }
                }
                mediaUserErrors {
                    field
                    message
                }
            }
        }
        """
        
        variables = {
            "productId": product_id,
            "media": [{
                "mediaContentType": "IMAGE",
                "originalSource": image_url,
                "alt": "Product Image"  # Optional alt text
            }]
        }
        
        return mutation, variables
    
    def assign_product_to_collections_mutation(self, product_id: str, collection_ids: List[str]) -> Tuple[str, Dict[str, Any]]:
        """
        Create a mutation to assign a product to multiple collections.
        
        Args:
            product_id: Shopify product ID
            collection_ids: List of collection IDs to assign the product to
            
        Returns:
            Tuple of (mutation_string, variables)
        """
        mutation = """
        mutation collectionAddProducts($id: ID!, $productIds: [ID!]!) {
            collectionAddProducts(id: $id, productIds: $productIds) {
                collection {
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
        
        # We need to call this mutation once per collection
        # Return the mutation template and the product_id for use in batch operations
        variables = {
            "productIds": [product_id]
        }
        
        return mutation, variables

    def remove_product_from_collection_mutation(self, product_id: str, collection_id: str) -> Tuple[str, Dict[str, Any]]:
        """
        Create a mutation to remove a product from a collection.
        """
        mutation = """
        mutation collectionRemoveProducts($id: ID!, $productIds: [ID!]!) {
            collectionRemoveProducts(id: $id, productIds: $productIds) {
                job { id }
                userErrors { field message }
            }
        }
        """
        variables = {
            "id": collection_id,
            "productIds": [product_id]
        }
        return mutation, variables

    def get_product_collections(self, product_id: str) -> List[Dict[str, Any]]:
        """
        Fetch current collections for a product.
        """
        query = """
        query($id: ID!) {
            product(id: $id) {
                collections(first: 50) {
                    edges {
                        node { id title handle ruleSet { appliedDisjunctively } }
                    }
                }
            }
        }
        """
        try:
            resp = self.shopify_client._make_request(query, {"id": product_id})
            edges = (resp.get('data') or {}).get('product', {}).get('collections', {}).get('edges', [])
            return [e.get('node') for e in edges if e.get('node')]
        except Exception as e:
            logger.debug(f"Failed fetching product collections for {product_id}: {e}")
            return []

    def publish_product_to_online_store_mutation(self, product_id: str, publication_id: str) -> Tuple[str, Dict[str, Any]]:
        """
        Create mutation to publish a product using PublicationInput array (per Shopify docs).
        """
        mutation = """
        mutation publishablePublish($id: ID!, $input: [PublicationInput!]!) {
            publishablePublish(id: $id, input: $input) {
                publishable {
                    availablePublicationsCount { count }
                    resourcePublicationsCount { count }
                }
                userErrors { field message }
            }
        }
        """
        variables = {
            "id": product_id,
            "input": [
                { "publicationId": publication_id }
            ]
        }
        return mutation, variables

    def get_online_store_publication_id(self) -> Optional[str]:
        """
        Fetch and cache the Online Store publication ID.
        """
        if self._online_store_publication_id:
            return self._online_store_publication_id
        try:
            query = """
            query {
                publications(first: 10) {
                    edges { node { id name } }
                }
            }
            """
            resp = self.shopify_client._make_request(query)
            edges = (resp.get('data') or {}).get('publications', {}).get('edges', [])
            for edge in edges:
                node = edge.get('node') or {}
                name = (node.get('name') or '').lower()
                if 'online store' in name or 'loj' in name:
                    self._online_store_publication_id = node.get('id')
                    break
            return self._online_store_publication_id
        except Exception:
            return None

    def publish_product_to_online_store(self, product_id: str) -> bool:
        """
        Publish a product using input: [ { publicationId } ] as per Shopify docs.
        """
        publication_id = self.get_online_store_publication_id()
        if not publication_id:
            logger.warning("Online Store publication not found; skipping publish")
            return False
        try:
            mutation, variables = self.publish_product_to_online_store_mutation(product_id, publication_id)
            resp = self.shopify_client._make_request(mutation, variables)
            errs = (resp.get('data') or {}).get('publishablePublish', {}).get('userErrors', [])
            if errs:
                logger.warning(f"Publish errors: {errs}")
                return False
            logger.info("Published to Online Store via publicationId")
            return True
        except Exception as e:
            logger.warning(f"Publish failed: {e}")
            return False
    
    def create_variants_mutation(self, product_id: str, product: Dict[str, Any], location_id: str = "gid://shopify/Location/1") -> Tuple[str, Dict[str, Any]]:
        """
        Create GraphQL mutation for adding variants to a product (Step 2: Variants with pricing).
        
        Args:
            product_id: Shopify product ID
            product: Product data containing variant information
            location_id: Shopify location ID for inventory
            
        Returns:
            Tuple of (mutation_string, input_data)
        """
        mutation = """
        mutation productVariantsBulkCreate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
            productVariantsBulkCreate(productId: $productId, variants: $variants) {
                product { id }
                productVariants { id title price sku }
                userErrors { field message }
            }
        }
        """
        
        # Extract variant data from product
        variant_data = product.get('variants', [{}])[0]
        
        # Build variants input data with correct schema (2024-04+ API)
        variants_input = [{
            "price": str(variant_data.get('price') or "0"),
            "taxable": False,  # Don't add taxes to products
            # Use optionValues for dimensions that will appear in Variantes section
            "optionValues": [
                {
                    "name": f"{variant_data.get('height') or 0}cm",
                    "optionName": "Altura"
                },
                {
                    "name": f"{variant_data.get('width') or 0}cm",
                    "optionName": "Largura"
                },
                {
                    "name": f"{variant_data.get('depth') or 0}cm",
                    "optionName": "Profundidade"
                }
            ],
            # SKU goes inside inventoryItem
            "inventoryItem": {
                "sku": variant_data.get('sku') or "",
                "tracked": True,
                # Add measurements if available
                **self._build_measurement_object(variant_data)
            },
            "inventoryQuantities": [{
                "locationId": location_id,
                "availableQuantity": int(
                    variant_data.get('inventoryQuantities', [{}])[0].get('availableQuantity', 0)
                )
            }]
        }]
        
        # Build input data for variant creation
        input_data = {
            "productId": product_id,
            "variants": variants_input
        }
        
        # Debug logging
        logger.info(f"Variant creation input data (Step 2): {json.dumps(input_data, indent=2)}")
        
        return mutation, input_data
    
    def get_default_variant(self, product_id: str) -> Tuple[str, str]:
        """
        Get the default variant ID and inventory item ID for a product.
        
        Args:
            product_id: Shopify product ID
            
        Returns:
            Tuple of (variant_id, inventory_item_id)
        """
        query = """
        query($id: ID!){
            product(id: $id) {
                variants(first: 1) {
                    edges {
                        node {
                            id
                            sku
                            price
                            inventoryItem { id }
                        }
                    }
                }
            }
        }
        """
        
        response = self.shopify_client._make_request(query, {"id": product_id})
        edges = response["data"]["product"]["variants"]["edges"]
        
        if not edges:
            raise RuntimeError("No default variant returned by Shopify.")
        
        node = edges[0]["node"]
        return node["id"], node["inventoryItem"]["id"]
    
    def variant_bulk_update_mutation(self, product_id: str, variant_id: str, sku: str, price: str, weight: float = None):
        mutation = """
        mutation productVariantsBulkUpdate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
            productVariantsBulkUpdate(productId: $productId, variants: $variants) {
                product { id }
                productVariants { id price inventoryItem { id sku tracked } }
                userErrors { field message }
            }
        }
        """
        
        # Build inventoryItem with optional measurements
        inventory_item = {
            "sku": sku,
            "tracked": True
        }
        
        # Build measurement object if any dimension is provided
        measurement = {}
        
        # Add weight if provided
        if weight is not None and weight > 0:
            measurement["weight"] = {
                "value": float(weight),
                "unit": "GRAMS"  # XBZ Peso field comes in grams
            }
        
        # Note: height, width, depth are not supported in InventoryItemMeasurementInput
        # These will be handled as metafields instead
        
        # Add measurement to inventory item if any measurements were added
        if measurement:
            inventory_item["measurement"] = measurement
        
        variables = {
            "productId": product_id,
            "variants": [{
                "id": variant_id,
                "price": str(price),
                "taxable": False,  # Don't add taxes to products
                "inventoryItem": inventory_item
            }]
        }
        return mutation, variables

    def _build_measurement_object(self, variant_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Build measurement object for inventory item with weight and dimensions.
        
        Args:
            variant_data: Variant data containing measurement values
            
        Returns:
            Dictionary with measurement data or empty dict if no measurements
        """
        measurement = {}
        
        # Add weight if available
        weight = variant_data.get('weight')
        if weight is not None and float(weight) > 0:
            measurement["weight"] = {
                "value": float(weight),
                "unit": "GRAMS"
            }
        
        # Note: height, width, depth are not supported in InventoryItemMeasurementInput
        # These will be handled as metafields instead
        
        # Return measurement object if any measurements were added
        if measurement:
            return {"measurement": measurement}
        else:
            return {}

    def inventory_set_quantities(self, inventory_item_id: str, location_id: str, available: int) -> Tuple[str, Dict[str, Any]]:
        """
        Set inventory quantities at a location.
        
        Args:
            inventory_item_id: Shopify inventory item ID
            location_id: Shopify location ID
            available: Available quantity
            
        Returns:
            Tuple of (mutation_string, variables)
        """
        mutation = """
        mutation inventorySetQuantities($inventoryItemId: ID!, $locationId: ID!, $available: Int!) {
            inventorySetQuantities(input: {
                reason: CORRECTION
                name: "xbz-initial-load"
                quantities: [
                    { inventoryItemId: $inventoryItemId, locationId: $locationId, quantity: $available }
                ]
            }) {
                userErrors { field message }
            }
        }
        """
        
        variables = {
            "inventoryItemId": inventory_item_id,
            "locationId": location_id,
            "available": int(available)
        }
        return mutation, variables
    
    def inventory_adjust_quantities(self, inventory_item_id: str, location_id: str, desired: int, current: int = 0) -> Tuple[Optional[str], Optional[Dict[str, Any]]]:
        delta = int(desired) - int(current)
        if delta == 0:
            # nothing to do
            return None, None

        mutation = """
        mutation inventoryAdjustQuantities($input: InventoryAdjustQuantitiesInput!) {
            inventoryAdjustQuantities(input: $input) {
                userErrors { field message }
            }
        }
        """
        variables = {
            "input": {
                # MUST be one of: available, damaged, incoming, quality_control, reserved, safety_stock
                "name": "available",
                # MUST be one of: correction, cycle_count_available, damaged, movement_canceled, movement_created,
                # movement_received, movement_updated, other, promotion, quality_control, received, reservation_created,
                # reservation_deleted, reservation_updated, restock, safety_stock, shrinkage
                "reason": "correction",
                "changes": [{
                    "inventoryItemId": inventory_item_id,
                    "locationId": location_id,
                    "delta": int(delta)
                }]
            }
        }
        return mutation, variables

    def get_current_available(self, inventory_item_id: str, location_id: str) -> int:
        """
        Get the current available quantity for an inventory item at a specific location.
        
        Args:
            inventory_item_id: Shopify inventory item ID
            location_id: Shopify location ID
            
        Returns:
            Current available quantity
        """
        query = """
        query($id: ID!) {
            inventoryItem(id: $id) {
                inventoryLevels(first: 50) {
                    edges {
                        node {
                            location { id }
                            quantities(names: ["available"]) {
                                name
                                quantity
                            }
                        }
                    }
                }
            }
        }
        """
        
        try:
            resp = self.shopify_client._make_request(query, {"id": inventory_item_id})
            levels = resp["data"]["inventoryItem"]["inventoryLevels"]["edges"]
            
            for edge in levels:
                node = edge["node"]
                if node["location"]["id"] == location_id:
                    for q in (node.get("quantities") or []):
                        if q.get("name") == "available":
                            return int(q.get("quantity") or 0)
            
            return 0
            
        except Exception as e:
            logger.warning(f"Error fetching current available quantity: {e}")
            return 0

    def get_location_id(self) -> str:
        """
        Fetch the first available location ID from Shopify (cached).
        
        Returns:
            Location ID (GID format)
        """
        # Return cached location ID if available
        if self._location_id:
            return self._location_id
            
        try:
            query = """
            query {
                locations(first: 10) {
                    edges {
                        node {
                            id
                        }
                    }
                }
            }
            """
            
            response = self.shopify_client._make_request(query)
            
            if 'locations' in response['data']:
                locations = response['data']['locations']['edges']
                if locations:
                    self._location_id = locations[0]['node']['id']
                    logger.info(f"Using location: {self._location_id}")
                    return self._location_id
            
            logger.error("No locations found - cannot proceed without valid location ID")
            raise Exception("No locations available for inventory management")
            
        except Exception as e:
            logger.error(f"Error fetching location ID: {e} - cannot proceed without valid location ID")
            raise Exception(f"Failed to fetch location ID: {e}")
    
    def _prepare_tags_for_shopify(self, tags_string: str) -> List[str]:
        """
        Convert tags string from transformer to Shopify format.
        
        Args:
            tags_string: Comma-separated tags string from transformer
            
        Returns:
            List of tag strings for Shopify
        """
        if not tags_string:
            return []
        
        # Split by comma and clean up tags
        tags = []
        for tag in tags_string.split(','):
            tag = tag.strip()
            if tag and tag.lower() != "xbz":  # Exclude "xbz" tags
                tags.append(tag)
        
            
        return tags
    
    def _get_collection_ids_from_handles(self, collection_handles: List[str]) -> List[str]:
        """
        Convert collection handles to collection IDs using existing collections data.
        
        Args:
            collection_handles: List of collection handles
            
        Returns:
            List of collection IDs that exist in Shopify
        """
        collection_ids = []

        for raw_handle in collection_handles:
            # Exact handle first
            strict_id = self._strict_collection_id_by_handle(raw_handle)
            if strict_id:
                collection_ids.append(strict_id)
                logger.debug(f"Strict-resolved collection '{raw_handle}': {strict_id}")
                continue

            # Fallback: alias/fuzzy to handle, then strict on that handle
            resolved_handle = self._find_best_collection_handle(raw_handle)
            if resolved_handle:
                strict_id = self._strict_collection_id_by_handle(resolved_handle)
                if strict_id:
                    collection_ids.append(strict_id)
                    if resolved_handle != raw_handle:
                        logger.info(f"Resolved collection '{raw_handle}' -> '{resolved_handle}' → {strict_id}")
                    continue

            logger.warning(f"Collection not found for handle '{raw_handle}' (resolved: '{resolved_handle}')")

        return collection_ids

    def _strict_collection_id_by_handle(self, handle: str) -> Optional[str]:
        """
        Resolve a collection ID ensuring the collection's handle matches exactly.
        If local cache is inconsistent, refresh from Shopify and update caches.
        """
        if not handle:
            return None
        # Check local cache
        coll = self.existing_collections.get(handle)
        if coll:
            cid = coll.get('id')
            if cid:
                rev = (self.collections_by_id.get(cid, {}) or {})
                if rev.get('handle') == handle:
                    return cid
        # Refresh from Shopify
        try:
            live = self.shopify_client.get_collection_by_handle(handle)
            if live and live.get('id') and (live.get('handle') == handle):
                cid = live['id']
                # Update caches
                self.existing_collections[handle] = live
                self.collections_by_id[cid] = live
                return cid
        except Exception as e:
            logger.debug(f"Strict collection resolve failed for '{handle}': {e}")
        return None
    
    def _validate_product_input(self, input_data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Validate and clean product input data for Shopify GraphQL API.
        
        Args:
            input_data: Raw input data
            
        Returns:
            Validated and cleaned input data
        """
        # Ensure required fields are not empty
        if not input_data.get('title'):
            input_data['title'] = 'Untitled Product'
        
        # Ensure status is valid (must be uppercase)
        if input_data.get('status') not in ['ACTIVE', 'ARCHIVED', 'DRAFT']:
            input_data['status'] = 'ACTIVE'
        
        return input_data
    
    def create_product_variant_mutation(self, product_id: str, variant_data: Dict[str, Any]) -> str:
        """
        Create a GraphQL mutation to create a product variant.
        
        Args:
            product_id: The Shopify product ID
            variant_data: Variant data
            
        Returns:
            GraphQL mutation string
        """
        mutation = """
        mutation productVariantsBulkCreate($productId: ID!, $variants: [ProductVariantsBulkInput!]!) {
            productVariantsBulkCreate(productId: $productId, variants: $variants) {
                product {
                    id
                }
                productVariants {
                    id
                    title
                    price
                    sku
                }
                userErrors {
                    field
                    message
                }
            }
        }
        """
        
        # Build variant input for productVariantsBulkCreate
        input_data = {
            "productId": product_id,
            "variants": [{
                "price": str(variant_data.get('price', '0')),
                "taxable": False,  # Don't add taxes to products
                "optionValues": [{
                    "name": "Title",
                    "value": "Default Title"
                }],
                "inventoryItem": {
                    "sku": variant_data.get('sku', ''),
                    "tracked": True
                },
                "inventoryQuantities": [{
                    "locationId": "gid://shopify/Location/1",  # Default location ID
                    "availableQuantity": int(variant_data.get('inventoryQuantity', 0))
                }]
            }]
        }
        
        # Clean input data - only keep non-empty values
        cleaned_data = {}
        for key, value in input_data.items():
            if value is not None and value != '':
                cleaned_data[key] = value
        
        return mutation, cleaned_data
    
    def update_product_description_mutation(self, product_id: str, description: str) -> str:
        """
        Create a GraphQL mutation to update product description.
        
        Args:
            product_id: The Shopify product ID
            description: Product description in HTML format
            
        Returns:
            GraphQL mutation string and input data
        """
        mutation = """
        mutation productUpdate($input: ProductInput!) {
            productUpdate(input: $input) {
                product {
                    id
                    title
                    descriptionHtml
                }
                userErrors {
                    field
                    message
                }
            }
        }
        """
        
        # Build update input
        input_data = {
            "id": product_id,
            "descriptionHtml": description
        }
        
        return mutation, input_data
    
    def update_product_mutation(self, product_id: str, updates: Dict[str, Any]) -> str:
        """
        Create GraphQL mutation for updating an existing product.
        
        Args:
            product_id: Shopify product ID
            updates: Fields to update
            
        Returns:
            GraphQL mutation string
        """
        mutation = f"""
        mutation productUpdate($input: ProductInput!) {{
            productUpdate(input: $input) {{
                product {{
                    id
                    title
                    handle
                }}
                userErrors {{
                    field
                    message
                }}
            }}
        }}
        """
        
        # Build input object
        input_data = {
            "id": product_id
        }
        
        # Add fields to update (match field names from comparison)
        if 'title' in updates:
            input_data['title'] = updates['title']
        if 'descriptionHtml' in updates:
            input_data['descriptionHtml'] = updates['descriptionHtml']
        if 'productType' in updates:
            input_data['productType'] = updates['productType']
        if 'vendor' in updates:
            input_data['vendor'] = updates['vendor']
        if 'tags' in updates:
            input_data['tags'] = updates['tags']
        if 'status' in updates:
            input_data['status'] = updates['status']
        
        return mutation, input_data
    
    
    def create_metafield_mutation(self, product_id: str, universal_id: str) -> str:
        """
        Create GraphQL mutation for adding a metafield to a product.
        
        Args:
            product_id: Shopify product ID
            universal_id: Universal product ID value
            
        Returns:
            GraphQL mutation string
        """
        mutation = f"""
        mutation metafieldsSet($metafields: [MetafieldsSetInput!]!) {{
            metafieldsSet(metafields: $metafields) {{
                metafields {{
                    id
                    namespace
                    key
                    value
                }}
                userErrors {{
                    field
                    message
                }}
            }}
        }}
        """
        
        input_data = {
            "metafields": [{
                "ownerId": product_id,
                "namespace": "custom",
                "key": "universal_product_id",
                "value": universal_id,
                "type": "single_line_text_field"
            }]
        }
        
        return mutation, input_data
    
    def process_products(self, transformed_products: List[Dict[str, Any]]) -> Dict[str, Any]:
        """
        Process all transformed products in a single loop: compare → create/update/skip with collection assignment.
        
        Args:
            transformed_products: List of transformed XBZ products
            
        Returns:
            Processing summary
        """
        import time
        from datetime import datetime
        
        logger.info(f"Processing {len(transformed_products)} transformed products in single loop...")
        
        # Progress tracking
        total_products = len(transformed_products)
        start_time = time.time()
        last_progress_time = start_time
        progress_logger = logging.getLogger('progress')
        
        # Track seen codes to prevent duplicates within the same run
        seen_codes = set(self.existing_products.keys())
        
        # Results tracking
        results = {
            'created': 0,
            'updated': 0,
            'skipped': 0,
            'collection_assignments': 0,
            'published': 0,
            'errors': []
        }
        
        # Show initial progress
        progress_logger.info(f"🚀 Starting product processing... ({total_products} products)")
        progress_logger.info("📁 Detailed logs: logs/etl-*.log")
        progress_logger.info("")

        for product in transformed_products:
            unique_code = self._normalize_unique_code(product.get('unique_code'))
            
            if not unique_code:
                logger.warning(f"Product {product.get('title')} has no unique_code, skipping")
                continue
            
            product_title = product.get('title', 'Unknown')
            transformed_sku = self._extract_sku_from_transformed(product)
            
            # Check if product exists in Shopify based on unique_code or SKU fallback
            if unique_code in self.existing_products or (transformed_sku in self.existing_products_by_sku):
                # Product exists, compare and update if needed
                shopify_product = self.existing_products.get(unique_code) or self.existing_products_by_sku.get(transformed_sku)
                needs_update = self.compare_products(product, shopify_product)
                
                if needs_update:
                    logger.info(f"Updating product: {product_title}")
                    try:
                        # Update the product
                        update_result = self._update_product_complete(product, shopify_product)
                        if update_result['success']:
                            results['updated'] += 1
                            results['collection_assignments'] += update_result.get('collection_assignments', 0)
                            logger.debug(f"✅ Successfully updated product: {product_title}")
                        else:
                            results['errors'].extend(update_result.get('errors', []))
                            logger.error(f"❌ Failed to update product: {product_title}")
                    except Exception as e:
                        logger.error(f"Error updating product {product_title}: {e}")
                        results['errors'].append(str(e))
                else:
                    results['skipped'] += 1
                    logger.debug(f"⏭️ Product {product_title} (code: {unique_code}) is up to date, no changes needed")
            else:
                # Prevent duplicate creations within the same batch
                if unique_code in seen_codes:
                    logger.warning(f"Duplicate unique_code '{unique_code}' detected in input batch - skipping subsequent occurrence")
                    continue
                
                # Product doesn't exist, create it
                logger.info(f"Creating product: {product_title}")
                try:
                    create_result = self._create_product_complete(product)
                    if create_result['success']:
                        results['created'] += 1
                        results['collection_assignments'] += create_result.get('collection_assignments', 0)
                        results['published'] += create_result.get('published', 0)
                        logger.debug(f"✅ Successfully created product: {product_title}")
                    else:
                        results['errors'].extend(create_result.get('errors', []))
                        logger.error(f"❌ Failed to create product: {product_title}")
                except Exception as e:
                    logger.error(f"Error creating product {product_title}: {e}")
                    results['errors'].append(str(e))
                
                seen_codes.add(unique_code)
            
            # Progress display - show every 100 products or every 30 seconds
            current_time = time.time()
            processed_count = results['created'] + results['updated'] + results['skipped']
            
            should_show_progress = (
                processed_count % 100 == 0 or  # Every 100 products
                (current_time - last_progress_time) >= 30 or  # Every 30 seconds
                processed_count == total_products  # Final update
            )
            
            if should_show_progress:
                elapsed_time = current_time - start_time
                progress_percent = (processed_count / total_products) * 100
                
                # Calculate ETA
                if processed_count > 0:
                    avg_time_per_product = elapsed_time / processed_count
                    remaining_products = total_products - processed_count
                    eta_seconds = remaining_products * avg_time_per_product
                    eta_str = f"ETA: {int(eta_seconds//60)}m {int(eta_seconds%60)}s"
                else:
                    eta_str = "ETA: calculating..."
                
                # Clean progress display
                progress_logger.info(
                    f"🔄 Progress: {processed_count:,}/{total_products:,} "
                    f"({progress_percent:.1f}%) | "
                    f"✅ {results['created']:,} created | "
                    f"🔄 {results['updated']:,} updated | "
                    f"⏭️ {results['skipped']:,} skipped | "
                    f"⚠️ {len(results['errors'])} errors | "
                    f"{eta_str}"
                )
                last_progress_time = current_time
        
        # Final summary
        elapsed_time = time.time() - start_time
        progress_logger.info("")
        progress_logger.info("🎉 Processing completed!")
        progress_logger.info(f"📊 Final Results:")
        progress_logger.info(f"   ✅ Created: {results['created']:,} products")
        progress_logger.info(f"   🔄 Updated: {results['updated']:,} products") 
        progress_logger.info(f"   ⏭️ Skipped: {results['skipped']:,} products")
        progress_logger.info(f"   📁 Collection assignments: {results['collection_assignments']:,}")
        progress_logger.info(f"   🌐 Published: {results['published']:,} products")
        progress_logger.info(f"   ⚠️ Errors: {len(results['errors'])}")
        progress_logger.info(f"   ⏱️ Total time: {int(elapsed_time//60)}m {int(elapsed_time%60)}s")
        progress_logger.info("")
        
        logger.info(f"Single-loop processing completed!")
        logger.info(f"Created: {results['created']} products")
        logger.info(f"Updated: {results['updated']} products")
        logger.info(f"Skipped: {results['skipped']} products")
        logger.info(f"Collection assignments: {results['collection_assignments']}")
        logger.info(f"Published: {results['published']} products")
        logger.info(f"Errors: {len(results['errors'])}")
        
        return {
            'total_processed': len(transformed_products),
            'created': results['created'],
            'updated': results['updated'],
            'skipped': results['skipped'],
            'collection_assignments': results['collection_assignments'],
            'published': results['published'],
            'errors': results['errors']
        }
    
    def _create_product_complete(self, product: Dict[str, Any]) -> Dict[str, Any]:
        """
        Create a complete product with all fields and collection assignment.
        
        Args:
            product: Transformed XBZ product
            
        Returns:
            Result dictionary with success status and details
        """
        result = {
            'success': False,
            'collection_assignments': 0,
            'published': 0,
            'errors': []
        }
        
        try:
            # Step 1: Create the product with basic info
            mutation, input_data = self.create_product_mutation(product)
            response = self.shopify_client._make_request(mutation, {"input": input_data})

            if 'productCreate' in response.get('data', {}):
                product_data = response['data']['productCreate']
                if product_data.get('product'):
                    title = product_data['product']['title']
                    product_id = product_data['product']['id']
                    logger.debug(f"Step 1 - Created product: {title}")
                    
                    # Store product ID for collection assignment
                    unique_code = self._normalize_unique_code(product.get('unique_code', ''))
                    if unique_code:
                        self.created_product_ids[unique_code] = product_id
                        self.resolved_product_ids[unique_code] = product_id
                    self.processed_product_ids.add(product_id)

                    # Step 2: Update variant with pricing and inventory
                    if product.get('variants'):
                        try:
                            location_id = self.get_location_id()
                            variant_id, inventory_item_id = self.get_default_variant(product_id)

                            # Update price, SKU, and weight
                            v = product['variants'][0] or {}
                            sku = v.get('sku') or ""
                            price = str(v.get('price') or "0")
                            weight = v.get('weight')

                            m_var, vars_var = self.variant_bulk_update_mutation(product_id, variant_id, sku, price, weight)
                            resp_var = self.shopify_client._make_request(m_var, vars_var)
                            var_errors = (resp_var or {}).get("data", {}).get("productVariantsBulkUpdate", {}).get("userErrors", [])
                            if var_errors:
                                logger.warning(f"Variant bulk update errors: {var_errors}")
                                result['errors'].extend(var_errors)
                            else:
                                logger.debug(f"Step 2a - Updated variant price/SKU for: {title}")

                            # Update inventory
                            desired_available = int((v.get("inventoryQuantities") or [{}])[0].get("availableQuantity", 0))
                            if desired_available > 0:
                                current_available = self.get_current_available(inventory_item_id, location_id)
                                mutation, variables = self.inventory_adjust_quantities(
                                    inventory_item_id, location_id, desired_available, current=current_available
                                )
                                if mutation and variables:
                                    resp_adj = self.shopify_client._make_request(mutation, variables)
                                    adj_errors = (resp_adj or {}).get("data", {}).get("inventoryAdjustQuantities", {}).get("userErrors", [])
                                    if adj_errors:
                                        logger.warning(f"Inventory adjustment errors: {adj_errors}")
                                        result['errors'].extend(adj_errors)
                                    else:
                                        logger.debug(f"Step 2b - Updated inventory for: {title}")

                        except Exception as e:
                            logger.error(f"Error updating variant for {title}: {e}")
                            result['errors'].append(f"Variant update error: {str(e)}")

                    # Step 3: Attach image if available
                    featured_image = product.get('featuredImage') or {}
                    if featured_image.get('originalSource'):
                        try:
                            image_url = featured_image['originalSource']
                            mutation, variables = self.attach_product_image_mutation(product_id, image_url)
                            response = self.shopify_client._make_request(mutation, variables)
                            img_errors = response.get('data', {}).get('productCreateMedia', {}).get('userErrors', [])
                            if img_errors:
                                logger.warning(f"Image attachment errors: {img_errors}")
                                result['errors'].extend(img_errors)
                            else:
                                logger.debug(f"Step 2c - Attached image for: {title}")
                        except Exception as e:
                            logger.error(f"Error attaching image for {title}: {e}")
                            result['errors'].append(f"Image attachment error: {str(e)}")

                    # Step 4: Publish to Online Store
                    try:
                        if self.publish_product_to_online_store(product_id):
                            result['published'] = 1
                            logger.debug(f"Step 2e - Published to Online Store: {title}")
                    except Exception as e:
                        logger.warning(f"Error publishing product {title}: {e}")
                        result['errors'].append(f"Publishing error: {str(e)}")

                    # Step 5: Collection assignment
                    if unique_code:
                        collection_handles = product.get('processing_metadata', {}).get('collection_handles', [])
                        if not collection_handles:
                            collection_handles = ['diversos']
                        if isinstance(collection_handles, list) and len(collection_handles) > 1:
                            collection_handles = [collection_handles[0]]
                        
                        if collection_handles:
                            try:
                                collection_ids = self._get_collection_ids_from_handles(collection_handles)
                                if collection_ids:
                                    for collection_id in collection_ids:
                                        try:
                                            c_obj = self.collections_by_id.get(collection_id) or {}
                                            if c_obj.get('ruleSet'):
                                                logger.info(f"Skipping manual assignment to smart collection '{c_obj.get('title','Unknown')}'")
                                                continue
                                            
                                            mutation, variables = self.assign_product_to_collections_mutation(product_id, [])
                                            variables['id'] = collection_id
                                            variables['productIds'] = [product_id]
                                            
                                            response = self.shopify_client._make_request(mutation, variables)
                                            
                                            if 'data' in response and 'collectionAddProducts' in response['data']:
                                                collection_data = response['data']['collectionAddProducts']
                                                collection_errors = collection_data.get('userErrors', [])
                                                
                                                if not collection_errors:
                                                    result['collection_assignments'] += 1
                                                    logger.debug(f"Successfully assigned product to collection: {collection_data.get('collection', {}).get('title', 'Unknown')}")
                                                else:
                                                    logger.warning(f"Collection assignment errors: {collection_errors}")
                                                    result['errors'].extend(collection_errors)
                                        except Exception as e:
                                            logger.error(f"Error assigning product to collection {collection_id}: {e}")
                                            result['errors'].append(f"Collection assignment error: {str(e)}")
                            except Exception as e:
                                logger.error(f"Error processing collection assignments for {unique_code}: {e}")
                                result['errors'].append(f"Collection processing error: {str(e)}")

                    result['success'] = True
                    logger.debug(f"🎉 Successfully created complete product: {title}")

                else:
                    errors = product_data.get('userErrors', [])
                    result['errors'].extend(errors)
                    logger.error(f"Failed to create product {product.get('title')}: {errors}")
            else:
                logger.error(f"Unexpected product creation response: {response}")
                result['errors'].append("Unexpected response from product creation")

        except Exception as e:
            logger.error(f"Error creating product {product.get('title')}: {e}")
            result['errors'].append(str(e))

        return result
    
    def _update_product_complete(self, product: Dict[str, Any], shopify_product: Dict[str, Any]) -> Dict[str, Any]:
        """
        Update a complete product with all fields and collection assignment.
        
        Args:
            product: Transformed XBZ product
            shopify_product: Existing Shopify product
            
        Returns:
            Result dictionary with success status and details
        """
        result = {
            'success': False,
            'collection_assignments': 0,
            'errors': []
        }
        
        try:
            product_title = product.get('title', 'Unknown')
            product_id = shopify_product['id']
            unique_code = self._normalize_unique_code(product.get('unique_code', ''))

            # Step 1: Update product-level fields
            product_updates = {
                'title': product.get('title'),
                'descriptionHtml': product.get('descriptionHtml'),
                'productType': product.get('productType'),
                'vendor': 'WeMadan',
                'tags': self._prepare_tags_for_shopify(product.get('processing_metadata', {}).get('tags', '')),
                'status': (product.get('status') or 'ACTIVE').strip().upper()
            }
            
            mutation, input_data = self.update_product_mutation(product_id, product_updates)
            response = self.shopify_client._make_request(mutation, {"input": input_data})

            if 'productUpdate' in response.get('data', {}):
                product_data = response['data']['productUpdate']
                if product_data.get('product'):
                    logger.info(f"  ✓ Updated product fields for: {product_title}")
                    
                    # Store product ID for collection assignment
                    if unique_code:
                        self.resolved_product_ids[unique_code] = product_id
                    self.processed_product_ids.add(product_id)

                    # Step 2: Update variant fields
                    variant_data = product.get('variants', [{}])[0] if product.get('variants') else {}
                    if variant_data:
                        try:
                            location_id = self.get_location_id()
                            variant_id, inventory_item_id = self.get_default_variant(product_id)
                            
                            price = str(variant_data.get('price', '0'))
                            sku = str(variant_data.get('sku', ''))
                            weight = variant_data.get('weight')
                            
                            mutation, variables = self.variant_bulk_update_mutation(product_id, variant_id, sku, price, weight)
                            response = self.shopify_client._make_request(mutation, variables)
                            
                            var_errors = response.get('data', {}).get('productVariantsBulkUpdate', {}).get('userErrors', [])
                            if var_errors:
                                logger.warning(f"Variant update errors for {product_title}: {var_errors}")
                                result['errors'].extend(var_errors)
                            else:
                                logger.info(f"  ✓ Updated variant (price: {price}, SKU: {sku}, weight: {weight}g) for: {product_title}")
                            
                            # Step 3: Update inventory
                            inventory_data = variant_data.get('inventoryQuantities', [{}])
                            desired_inventory = int(inventory_data[0].get('availableQuantity', 0)) if inventory_data else 0
                            current_inventory = self.get_current_available(inventory_item_id, location_id)
                            
                            mutation, variables = self.inventory_adjust_quantities(
                                inventory_item_id, location_id, desired_inventory, current=current_inventory
                            )
                            
                            if mutation and variables:
                                response = self.shopify_client._make_request(mutation, variables)
                                inv_errors = response.get('data', {}).get('inventoryAdjustQuantities', {}).get('userErrors', [])
                                if inv_errors:
                                    logger.warning(f"Inventory update errors for {product_title}: {inv_errors}")
                                    result['errors'].extend(inv_errors)
                                else:
                                    delta = desired_inventory - current_inventory
                                    logger.info(f"  ✓ Updated inventory for {product_title}: {current_inventory} → {desired_inventory} (delta: {delta:+d})")
                            else:
                                logger.info(f"  ✓ No inventory adjustment needed for {product_title}")
                                    
                        except Exception as e:
                            logger.error(f"Error updating variants for {product_title}: {e}")
                            result['errors'].append(f"Variant update error for {product_title}: {str(e)}")

                    # Step 4: Update image if different
                    xbz_featured_image = product.get('featuredImage') or {}
                    shopify_featured_image = shopify_product.get('featuredImage') or {}
                    xbz_image_url = xbz_featured_image.get('originalSource', '').strip()
                    shopify_image_url = shopify_featured_image.get('originalSource', '').strip()
                    if xbz_image_url and xbz_image_url != shopify_image_url:
                        try:
                            mutation, variables = self.attach_product_image_mutation(product_id, xbz_image_url)
                            response = self.shopify_client._make_request(mutation, variables)
                            img_errors = response.get('data', {}).get('productCreateMedia', {}).get('userErrors', [])
                            if img_errors:
                                logger.warning(f"Image update errors for {product_title}: {img_errors}")
                                result['errors'].extend(img_errors)
                            else:
                                logger.info(f"  ✓ Updated image for: {product_title}")
                        except Exception as e:
                            logger.error(f"Error updating image for {product_title}: {e}")
                            result['errors'].append(f"Image update error: {str(e)}")

                    # Step 5: Collection assignment
                    if unique_code:
                        collection_handles = product.get('processing_metadata', {}).get('collection_handles', [])
                        if not collection_handles:
                            collection_handles = ['diversos']
                        if isinstance(collection_handles, list) and len(collection_handles) > 1:
                            collection_handles = [collection_handles[0]]
                        
                        if collection_handles:
                            try:
                                collection_ids = self._get_collection_ids_from_handles(collection_handles)
                                if collection_ids:
                                    # Get current collections for this product to avoid duplicates
                                    current_collections = self.get_product_collections(product_id)
                                    current_manual_ids = {c['id'] for c in current_collections if not c.get('ruleSet')}
                                    
                                    # Assign product to each collection (only if not already there)
                                    for collection_id in collection_ids:
                                        try:
                                            c_obj = self.collections_by_id.get(collection_id) or {}
                                            if c_obj.get('ruleSet'):
                                                logger.info(f"Skipping manual assignment to smart collection '{c_obj.get('title','Unknown')}'")
                                                continue
                                            
                                            # Skip if already in this collection
                                            if collection_id in current_manual_ids:
                                                logger.info(f"Product already in collection '{c_obj.get('title','Unknown')}' - skipping")
                                                continue
                                            
                                            mutation, variables = self.assign_product_to_collections_mutation(product_id, [])
                                            variables['id'] = collection_id
                                            variables['productIds'] = [product_id]
                                            
                                            response = self.shopify_client._make_request(mutation, variables)
                                            
                                            if 'data' in response and 'collectionAddProducts' in response['data']:
                                                collection_data = response['data']['collectionAddProducts']
                                                collection_errors = collection_data.get('userErrors', [])
                                                
                                                if not collection_errors:
                                                    result['collection_assignments'] += 1
                                                    logger.debug(f"Successfully assigned product to collection: {collection_data.get('collection', {}).get('title', 'Unknown')}")
                                                else:
                                                    logger.warning(f"Collection assignment errors: {collection_errors}")
                                                    result['errors'].extend(collection_errors)
                                            else:
                                                logger.warning(f"Unexpected collection assignment response: {response}")
                                                
                                        except Exception as e:
                                            logger.error(f"Error assigning product to collection {collection_id}: {e}")
                                            result['errors'].append(f"Collection assignment error: {str(e)}")
                            except Exception as e:
                                logger.error(f"Error processing collection assignments for {unique_code}: {e}")
                                result['errors'].append(f"Collection processing error: {str(e)}")

                    result['success'] = True
                    logger.info(f"🎉 Successfully updated complete product: {product_title}")

                else:
                    errors = product_data.get('userErrors', [])
                    result['errors'].extend(errors)
                    logger.error(f"Failed to update product {product_title}: {errors}")
            else:
                logger.error(f"Unexpected product update response for {product_title}: {response}")
                result['errors'].append("Unexpected response from product update")

        except Exception as e:
            logger.error(f"Error updating product {product.get('title')}: {e}")
            result['errors'].append(str(e))

        return result
    
    def execute_operations(self) -> Dict[str, Any]:
        """
        Execute all product operations (create, update, collection assignments).

        Returns:
            Execution summary
        """
        logger.info("Executing product operations...")

        results = {
            'created': 0,
            'updated': 0,
            'collection_assignments': 0,
            'published': 0,
            'errors': []
        }

        # Create new products using two-step approach
        for product in self.products_to_create:
            try:
                # Step 1: Create the product with basic info (title, description, type, vendor, tags, status, SEO)
                mutation, input_data = self.create_product_mutation(product)
                response = self.shopify_client._make_request(mutation, {"input": input_data})

                # Log cost information if available
                if 'extensions' in response and 'cost' in response['extensions']:
                    cost_info = response['extensions']['cost']
                    throttle_info = cost_info.get('throttleStatus', {})
                    logger.info(f"Product creation cost: {cost_info.get('requestedQueryCost', 'N/A')}")
                    logger.info(f"Throttle status: {throttle_info.get('currentlyAvailable', 'N/A')}/{throttle_info.get('maximumAvailable', 'N/A')}")

                if 'productCreate' in response.get('data', {}):
                    product_data = response['data']['productCreate']
                    if product_data.get('product'):
                        results['created'] += 1
                        title = product_data['product']['title']
                        product_id = product_data['product']['id']
                        logger.debug(f"Step 1 - Created product: {title}")
                        
                        # Store product ID for collection assignment
                        unique_code = self._normalize_unique_code(product.get('unique_code', ''))
                        if unique_code:
                            self.created_product_ids[unique_code] = product_id
                            self.resolved_product_ids[unique_code] = product_id
                        # Track processed product id
                        self.processed_product_ids.add(product_id)

                        # Step 2: Update the default variant with pricing and inventory (separate calls)
                        if product.get('variants'):
                            try:
                                # Get location and default variant + inventory item
                                location_id = self.get_location_id()
                                variant_id, inventory_item_id = self.get_default_variant(product_id)

                                # --- 2a) Price + SKU (bulk update for existing variant, no inventory here) ---
                                v = product['variants'][0] or {}
                                sku = v.get('sku') or ""
                                price = str(v.get('price') or "0")
                                weight = v.get('weight')  # Weight from XBZ Peso field

                                m_var, vars_var = self.variant_bulk_update_mutation(product_id, variant_id, sku, price, weight)
                                resp_var = self.shopify_client._make_request(m_var, vars_var)
                                var_section = (resp_var or {}).get("data", {}).get("productVariantsBulkUpdate") or {}
                                var_errors = var_section.get("userErrors", [])
                                if var_errors:
                                    logger.warning(f"Variant bulk update errors: {var_errors}")
                                else:
                                    logger.debug(f"Step 2a - Updated variant price/SKU for: {title}")

                                # --- 2b) Inventory (adjust available quantity only) ---
                                # Desired available quantity from QuantidadeDisponivelEstoquePrincipal
                                desired_available = int((v.get("inventoryQuantities") or [{}])[0].get("availableQuantity", 0))

                                if desired_available > 0:
                                    # Get current available quantity to avoid double-counting on reruns
                                    current_available = self.get_current_available(inventory_item_id, location_id)
                                    
                                    # Use the inventory_adjust_quantities method (available quantity only)
                                    mutation, variables = self.inventory_adjust_quantities(
                                        inventory_item_id, location_id, desired_available, current=current_available
                                    )
                                    
                                    if mutation and variables:
                                        try:
                                            resp_adj = self.shopify_client._make_request(mutation, variables)
                                            adj_section = (resp_adj or {}).get("data", {}).get("inventoryAdjustQuantities") or {}
                                            adj_errors = adj_section.get("userErrors", [])
                                            if adj_errors:
                                                logger.warning(f"Inventory adjust errors: {adj_errors}")
                                            else:
                                                delta = desired_available - current_available
                                                logger.info(f"Step 2b - Adjusted available inventory for: {title} ({current_available} → {desired_available}, delta: {delta:+d})")
                                        except Exception as e:
                                            logger.warning(f"Error adjusting inventory: {e}")
                                    else:
                                        logger.info(f"Step 2b - No inventory adjustment needed for: {title} (current={current_available}, desired={desired_available})")
                                else:
                                    logger.info(f"Step 2b - Skipped inventory adjust for: {title} (desired=0)")

                            except Exception as e:
                                logger.warning(f"Error updating variant for product {product.get('title')}: {e}")

                        # Step 2c: Attach image if available (attach before metafields)
                        # Try multiple possible locations for the image URL
                        image_url = None
                        
                        # Method 1: Direct in original_urls
                        if product.get("original_urls", {}).get("image_link"):
                            image_url = product["original_urls"]["image_link"]
                            logger.info(f"Step 2c - Found image in original_urls: {image_url}")
                        
                        # Method 2: In processing_metadata.original_urls
                        elif product.get("processing_metadata", {}).get("original_urls", {}).get("image_link"):
                            image_url = product["processing_metadata"]["original_urls"]["image_link"]
                            logger.info(f"Step 2c - Found image in processing_metadata.original_urls: {image_url}")
                        
                        # Method 3: In featuredImage.originalSource
                        elif product.get("featuredImage", {}).get("originalSource"):
                            image_url = product["featuredImage"]["originalSource"]
                            logger.info(f"Step 2c - Found image in featuredImage: {image_url}")
                        
                        # Method 4: In media array
                        elif product.get("media") and len(product["media"]) > 0 and product["media"][0].get("originalSource"):
                            image_url = product["media"][0]["originalSource"]
                            logger.info(f"Step 2c - Found image in media array: {image_url}")
                        
                        logger.info(f"Step 2c - Final image URL for {title}: {image_url}")
                        
                        if image_url:
                            try:
                                logger.info(f"Step 2c - Attempting to upload image: {image_url}")
                                mutation, variables = self.attach_product_image_mutation(product_id, image_url)
                                if logger.isEnabledFor(logging.DEBUG):
                                    logger.debug(f"Step 2c - Image mutation variables: {json.dumps(variables, indent=2)}")
                                
                                response = self.shopify_client._make_request(mutation, variables)
                                if logger.isEnabledFor(logging.DEBUG):
                                    logger.debug(f"Step 2c - Image upload response: {json.dumps(response, indent=2)}")
                                
                                # Check for errors in the response
                                if "data" in response and "productCreateMedia" in response["data"]:
                                    media_data = response["data"]["productCreateMedia"]
                                    image_errors = media_data.get("mediaUserErrors", [])
                                    
                                    if image_errors:
                                        logger.warning(f"Image upload errors for {title}: {image_errors}")
                                    else:
                                        media_items = media_data.get("media", [])
                                        if media_items:
                                            logger.info(f"Step 2c - Image uploaded successfully for: {title}")
                                            logger.info(f"Step 2c - Media created: {media_items}")
                                        else:
                                            logger.warning(f"Step 2c - No media items returned for: {title}")
                                else:
                                    logger.error(f"Step 2c - Unexpected response structure for {title}: {response}")
                                    
                            except Exception as e:
                                logger.error(f"Error uploading image for product {title}: {e}")
                                import traceback
                                logger.error(f"Full traceback: {traceback.format_exc()}")
                                # Continue even if image upload fails
                        else:
                            logger.info(f"Step 2c - No image URL available for: {title}")

                        # Step 2d: Create metafields for unique_code and vendor (with retry)
                        normalized_code = self._normalize_unique_code(unique_code) or (unique_code or "")
                        metafields_to_create = [
                            {
                                "ownerId": product_id,
                                "namespace": "product",
                                "key": "unique_code", 
                                "value": normalized_code,
                                "type": "single_line_text_field"
                            },
                            {
                                "ownerId": product_id,
                                "namespace": "product",
                                "key": "vendor",
                                "value": "XBZ",
                                "type": "single_line_text_field"
                            }
                        ]

                        mutation = """
                        mutation metafieldsSet($metafields: [MetafieldsSetInput!]!) {
                            metafieldsSet(metafields: $metafields) {
                                metafields { id namespace key value }
                                userErrors { field message }
                            }
                        }
                        """

                        attempts = 0
                        while attempts < 3:
                            try:
                                variables = {"metafields": metafields_to_create}
                                response = self.shopify_client._make_request(mutation, variables)
                                if "data" in response and "metafieldsSet" in response["data"]:
                                    metafields_data = response["data"]["metafieldsSet"]
                                    metafield_errors = metafields_data.get("userErrors", [])
                                    if metafield_errors:
                                        logger.warning(f"Metafield creation errors for {title}: {metafield_errors}")
                                        attempts += 1
                                        continue
                                    else:
                                        created_metafields = metafields_data.get("metafields", [])
                                        logger.info(f"Step 2d - Created {len(created_metafields)} metafields for: {title}")
                                    break
                                else:
                                    logger.error(f"Step 2d - Unexpected metafield response for {title}: {response}")
                                    break
                            except Exception as e:
                                attempts += 1
                                if attempts >= 3:
                                    logger.error(f"Error creating metafields for product {title}: {e}")

                        # Step 2e: Publish to Online Store if available
                        try:
                            if self.publish_product_to_online_store(product_id):
                                results['published'] += 1
                            logger.info(f"Step 2e - Publish attempted for: {title}")
                        except Exception as e:
                            logger.warning(f"Error publishing product {title}: {e}")

                        logger.info(f"Complete product created successfully: {title}")

                    else:
                        errors = product_data.get('userErrors', [])
                        results['errors'].extend(errors)
                        logger.error(f"Failed to create product {product.get('title')}: {errors}")
                        logger.error(f"Full response: {response}")
                        logger.error(f"Input data that failed: {json.dumps(input_data, indent=2)}")

            except Exception as e:
                logger.error(f"Error creating product {product.get('title')}: {e}")
                results['errors'].append(str(e))

        # Update existing products (complete update approach)
        for update_data in self.products_to_update:
            try:
                product = update_data['product']
                shopify_product = update_data['shopify_product']
                product_title = product.get('title', 'Unknown')
                product_id = shopify_product['id']
                

                logger.info(f"Updating entire product: {product_title}")

                # Step 1: Update product-level fields (title, description, vendor, type, tags)
                product_updates = {
                    'title': product.get('title'),
                    'descriptionHtml': product.get('descriptionHtml'),
                    'productType': product.get('productType'),
                    # Shopify display vendor
                    'vendor': 'WeMadan',
                    'tags': self._prepare_tags_for_shopify(product.get('processing_metadata', {}).get('tags', '')),
                    'status': (product.get('status') or 'ACTIVE').strip().upper()
                }
                
                mutation, input_data = self.update_product_mutation(product_id, product_updates)
                response = self.shopify_client._make_request(mutation, {"input": input_data})

                # Log cost information if available
                if 'extensions' in response and 'cost' in response['extensions']:
                    cost_info = response['extensions']['cost']
                    throttle_info = cost_info.get('throttleStatus', {})
                    logger.info(f"Product update cost: {cost_info.get('requestedQueryCost', 'N/A')}")
                    logger.info(f"Throttle status: {throttle_info.get('currentlyAvailable', 'N/A')}/{throttle_info.get('maximumAvailable', 'N/A')}")

                if 'productUpdate' in response.get('data', {}):
                    product_data = response['data']['productUpdate']
                    if product_data.get('product'):
                        logger.info(f"  ✓ Updated product fields for: {product_title}")
                    else:
                        errors = product_data.get('userErrors', [])
                        results['errors'].extend(errors)
                        logger.error(f"Failed to update product {product_title}: {errors}")
                        continue  # Skip variant updates if product update failed
                else:
                    logger.error(f"Unexpected product update response for {product_title}: {response}")
                    continue

                # Step 2: Update variant fields (price, SKU, weight)
                variant_data = product.get('variants', [{}])[0] if product.get('variants') else {}
                if variant_data:
                    try:
                        # Get variant and location info
                        location_id = self.get_location_id()
                        variant_id, inventory_item_id = self.get_default_variant(product_id)
                        
                        # Update price, SKU, and weight
                        price = str(variant_data.get('price', '0'))
                        sku = str(variant_data.get('sku', ''))
                        weight = variant_data.get('weight')
                        
                        mutation, variables = self.variant_bulk_update_mutation(product_id, variant_id, sku, price, weight)
                        response = self.shopify_client._make_request(mutation, variables)
                        
                        var_errors = response.get('data', {}).get('productVariantsBulkUpdate', {}).get('userErrors', [])
                        if var_errors:
                            logger.warning(f"Variant update errors for {product_title}: {var_errors}")
                            results['errors'].extend(var_errors)
                        else:
                            logger.info(f"  ✓ Updated variant (price: {price}, SKU: {sku}, weight: {weight}g) for: {product_title}")
                        
                        # Step 3: Update inventory quantity
                        inventory_data = variant_data.get('inventoryQuantities', [{}])
                        desired_inventory = int(inventory_data[0].get('availableQuantity', 0)) if inventory_data else 0
                        current_inventory = self.get_current_available(inventory_item_id, location_id)
                        
                        mutation, variables = self.inventory_adjust_quantities(
                            inventory_item_id, location_id, desired_inventory, current=current_inventory
                        )
                        
                        if mutation and variables:
                            response = self.shopify_client._make_request(mutation, variables)
                            inv_errors = response.get('data', {}).get('inventoryAdjustQuantities', {}).get('userErrors', [])
                            if inv_errors:
                                logger.warning(f"Inventory update errors for {product_title}: {inv_errors}")
                                results['errors'].extend(inv_errors)
                            else:
                                delta = desired_inventory - current_inventory
                                logger.info(f"  ✓ Updated inventory for {product_title}: {current_inventory} → {desired_inventory} (delta: {delta:+d})")
                        else:
                            logger.info(f"  ✓ No inventory adjustment needed for {product_title}")
                                
                    except Exception as e:
                        logger.error(f"Error updating variants for {product_title}: {e}")
                        results['errors'].append(f"Variant update error for {product_title}: {str(e)}")

                # Count as successfully updated
                results['updated'] += 1
                logger.info(f"🎉 Successfully updated entire product: {product_title}")

            except Exception as e:
                logger.error(f"Error updating product {product.get('title')}: {e}")
                results['errors'].append(str(e))

        # Step 3: Assign products to collections (only for current run subset)
        logger.info(f"Step 3: Collection assignment check - Found {len(self.collection_assignments)} products with collection assignments")
        if self.collection_assignments:
            logger.info(f"Step 3: Assigning products to collections... ({len(self.collection_assignments)} products with assignments)")
            for unique_code, collection_handles in self.collection_assignments.items():
                logger.info(f"Processing collection assignment for product code '{unique_code}': {collection_handles}")
                
                # Debug: Check if this is a created or updated product
                if unique_code in self.created_product_ids:
                    logger.debug(f"Product '{unique_code}' was created in this run")
                elif unique_code in self.existing_products:
                    logger.debug(f"Product '{unique_code}' was updated in this run")
                else:
                    logger.warning(f"Product '{unique_code}' not found in created or existing products")
                try:
                    # Find the created/updated product ID
                    product_id = None
                    
                    # Check if this is a newly created product
                    if unique_code in self.created_product_ids:
                        product_id = self.created_product_ids[unique_code]
                        logger.debug(f"Found newly created product for collection assignment: {product_id}")
                    
                    # Check if this is an existing product (for updates)
                    elif unique_code in self.existing_products:
                        product_id = self.existing_products[unique_code]['id']
                        logger.debug(f"Found existing product for collection assignment: {product_id}")
                    
                    # Fallback via SKU map (for cases matched by SKU)
                    if not product_id:
                        try:
                            sku = self.unique_code_to_sku.get(unique_code)
                            if sku and sku in self.existing_products_by_sku:
                                product_id = self.existing_products_by_sku[sku]['id']
                                logger.debug(f"Resolved product via SKU fallback for collection assignment: {sku} -> {product_id}")
                        except Exception:
                            pass
                    
                    if product_id:
                        # Get valid collection IDs
                        collection_ids = self._get_collection_ids_from_handles(collection_handles)
                        
                        if collection_ids:
                            # For newly created products, skip the current collections check
                            # For existing products, check current collections to avoid duplicates
                            is_newly_created = unique_code in self.created_product_ids
                            
                            if is_newly_created:
                                logger.debug(f"Product '{unique_code}' is newly created - skipping current collections check")
                                current_manual_ids = set()
                            else:
                                # Get current collections for this product to avoid duplicates
                                current_collections = self.get_product_collections(product_id)
                                current_manual_ids = {c['id'] for c in current_collections if not c.get('ruleSet')}
                                logger.debug(f"Product '{unique_code}' current manual collections: {[c.get('title', 'Unknown') for c in current_collections if not c.get('ruleSet')]}")
                            
                            # Assign product to each collection (only if not already there)
                            for collection_id in collection_ids:
                                try:
                                    # Skip smart (automated) collections; they assign via rules
                                    c_obj = self.collections_by_id.get(collection_id) or {}
                                    if c_obj.get('ruleSet'):
                                        logger.info(f"Skipping manual assignment to smart collection '{c_obj.get('title','Unknown')}'")
                                        continue
                                    
                                    # Skip if already in this collection (only for existing products)
                                    if collection_id in current_manual_ids:
                                        logger.info(f"Product already in collection '{c_obj.get('title','Unknown')}' - skipping")
                                        continue
                                    
                                    mutation, variables = self.assign_product_to_collections_mutation(product_id, [])
                                    variables['id'] = collection_id  # Set the collection ID
                                    variables['productIds'] = [product_id]  # Set the product ID
                                    
                                    response = self.shopify_client._make_request(mutation, variables)
                                    
                                    if 'data' in response and 'collectionAddProducts' in response['data']:
                                        collection_data = response['data']['collectionAddProducts']
                                        collection_errors = collection_data.get('userErrors', [])
                                        
                                        if not collection_errors:
                                            results['collection_assignments'] += 1
                                            logger.debug(f"Successfully assigned product to collection: {collection_data.get('collection', {}).get('title', 'Unknown')}")
                                        else:
                                            logger.warning(f"Collection assignment errors: {collection_errors}")
                                    else:
                                        logger.warning(f"Unexpected collection assignment response: {response}")
                                        
                                except Exception as e:
                                    logger.error(f"Error assigning product to collection {collection_id}: {e}")
                                    results['errors'].append(f"Collection assignment error: {str(e)}")
                        else:
                            # Fallback: force assignment to 'Diversos'
                            fallback_ids = self._get_collection_ids_from_handles(['diversos'])
                            if fallback_ids:
                                try:
                                    collection_id = fallback_ids[0]
                                    c_obj = self.collections_by_id.get(collection_id) or {}
                                    if c_obj.get('ruleSet'):
                                        logger.info("Skipping fallback assignment to smart collection 'diversos'")
                                        continue
                                    
                                    # For newly created products, skip the current collections check
                                    is_newly_created = unique_code in self.created_product_ids
                                    
                                    if not is_newly_created:
                                        # Check if already in fallback collection (only for existing products)
                                        current_collections = self.get_product_collections(product_id)
                                        current_manual_ids = {c['id'] for c in current_collections if not c.get('ruleSet')}
                                        if collection_id in current_manual_ids:
                                            logger.info(f"Product already in fallback collection '{c_obj.get('title','Unknown')}' - skipping")
                                            continue
                                    
                                    mutation, variables = self.assign_product_to_collections_mutation(product_id, [])
                                    variables['id'] = collection_id
                                    variables['productIds'] = [product_id]
                                    response = self.shopify_client._make_request(mutation, variables)
                                    if 'data' in response and 'collectionAddProducts' in response['data']:
                                        collection_data = response['data']['collectionAddProducts']
                                        collection_errors = collection_data.get('userErrors', [])
                                        if not collection_errors:
                                            results['collection_assignments'] += 1
                                            logger.info(f"Successfully assigned product to fallback collection: {collection_data.get('collection', {}).get('title', 'Unknown')}")
                                        else:
                                            logger.warning(f"Fallback collection assignment errors: {collection_errors}")
                                    else:
                                        logger.warning(f"Unexpected fallback collection assignment response: {response}")
                                except Exception as e:
                                    logger.error(f"Error assigning product to fallback collection: {e}")
                                    results['errors'].append(f"Fallback collection assignment error: {str(e)}")
                            else:
                                logger.warning(f"No valid collections found for handles: {collection_handles}")
                    else:
                        logger.warning(f"Could not find product ID for unique_code: {unique_code}")
                        
                except Exception as e:
                    logger.error(f"Error processing collection assignments for {unique_code}: {e}")
                    results['errors'].append(f"Collection processing error: {str(e)}")
        else:
            logger.warning("Step 3: No collection assignments found - products may not be getting assigned to collections")

        return results

    
    
    def load_products(self, csv_path: str, limit: int = None) -> Dict[str, Any]:
        """
        Complete product loading pipeline.
        
        Args:
            csv_path: Path to XBZ CSV file
            limit: Limit number of products to process (for testing)
            
        Returns:
            Loading summary
        """
        try:
            logger.info("Starting product loading pipeline...")
            
            # Step 1: Transform XBZ products
            logger.info("Step 1: Transforming XBZ products...")
            transformed_products, transform_summary = self.transformer.process_csv_file(csv_path)
            
            # Apply limit if specified (preserve original order)
            if limit and limit > 0:
                original_count = len(transformed_products)
                if limit < original_count:
                    transformed_products = transformed_products[:limit]
                    logger.info(f"Selected first {len(transformed_products)} products from {original_count} total products")
                    if transformed_products:
                        sample_products = [p.get('title', 'Unknown') for p in transformed_products[:3]]
                        logger.info(f"Sample products: {', '.join(sample_products)}{'...' if len(transformed_products) > 3 else ''}")
                    # Limit publish to the currently processed subset
                    self._limit_publish_to_subset = True
                else:
                    logger.info(f"Limit ({limit}) is greater than available products ({original_count}), processing all products")
            
            # Step 2: Fetch existing Shopify data
            logger.info("Step 2: Fetching existing Shopify data...")
            self.fetch_existing_data()
            
            # Step 3: Process products in single loop (create/update/skip with collection assignment)
            logger.info("Step 3: Processing products in single loop...")
            process_summary = self.process_products(transformed_products)
            
            # Combine summaries
            total_summary = {
                'transformation': transform_summary,
                'processing': process_summary,
                'execution': process_summary,  # process_products now returns execution results
                'timestamp': datetime.now().isoformat()
            }
            
            logger.info("Product loading pipeline completed!")
            logger.info(f"Created: {process_summary['created']} products")
            logger.info(f"Updated: {process_summary['updated']} products")
            logger.info(f"Skipped (no changes): {process_summary.get('skipped', 0)} products")
            logger.info(f"Collection assignments: {process_summary['collection_assignments']}")
            logger.info(f"Published: {process_summary.get('published', 0)} products")
            logger.info(f"Errors: {len(process_summary['errors'])}")
            
            return total_summary
            
        except Exception as e:
            logger.error(f"Product loading pipeline failed: {e}")
            raise


# Example usage
if __name__ == "__main__":
    try:
        loader = ShopifyProductLoader()
        
        # Test connection
        if loader.shopify_client.test_connection():
            print("✅ Successfully connected to Shopify!")
            
            # Load products from CSV
            csv_path = "data/output/products-20250909_161116.csv"
            summary = loader.load_products(csv_path)
            
            print(f"\n📊 Loading Summary:")
            print(f"Transformation: {summary['transformation']['total_processed']} products processed")
            print(f"Processing: {summary['processing']['to_create']} to create, {summary['processing']['to_update']} to update")
            print(f"Execution: {summary['execution']['created']} created, {summary['execution']['updated']} updated")
            
        else:
            print("❌ Failed to connect to Shopify")
            
    except Exception as e:
        print(f"❌ Error: {e}")
