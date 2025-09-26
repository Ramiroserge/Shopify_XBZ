"""
Shopify GraphQL Client

This module provides a client for interacting with Shopify's GraphQL API.
It handles authentication, rate limiting, and common operations.
"""

import os
import requests
import json
import time
from typing import Dict, List, Optional, Any
from datetime import datetime
import logging
from dotenv import load_dotenv
from utils.resilience import (
    resilient_operation,
    robust_requests_session,
    safe_json_response,
    APIError,
    RateLimitError
)

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ShopifyGraphQLClient:
    """Client for interacting with Shopify's GraphQL API."""
    
    def __init__(self):
        """Initialize the Shopify client with credentials from .env."""
        load_dotenv()
        
        # Get Shopify credentials from environment
        self.shop_domain = os.getenv('SHOPIFY_SHOP_DOMAIN')
        self.access_token = os.getenv('SHOPIFY_ACCESS_TOKEN')
        self.api_version = os.getenv('SHOPIFY_API_VERSION')
        
        # Validate required credentials
        if not self.shop_domain or not self.access_token:
            raise ValueError("SHOPIFY_SHOP_DOMAIN and SHOPIFY_ACCESS_TOKEN must be set in .env file")
        
        # Clean shop domain (remove https:// and trailing slash)
        self.shop_domain = self.shop_domain.replace('https://', '').replace('http://', '').rstrip('/')
        
        # Build API URL
        self.api_url = f"https://{self.shop_domain}/admin/api/{self.api_version}/graphql.json"
        
        # Set up headers
        self.headers = {
            'Content-Type': 'application/json',
            'X-Shopify-Access-Token': self.access_token,
            'User-Agent': 'XBZ-ETL/1.0'
        }
        
        # Rate limiting
        self.rate_limit_remaining = 40  # Default Shopify limit
        self.rate_limit_reset_time = None
        
        # Create robust session for Shopify API calls
        self.session = robust_requests_session(
            timeout=(15, 120),  # 15s connect, 120s read timeout for GraphQL
            max_retries=3,
            backoff_factor=1.5,
            pool_connections=5,
            pool_maxsize=10
        )
        
        logger.info(f"Shopify client initialized for shop: {self.shop_domain}")
        logger.info(f"API Version: {self.api_version}")
    
    def _handle_rate_limiting(self, response: requests.Response) -> None:
        """
        Handle Shopify's rate limiting headers.
        
        Args:
            response: HTTP response from Shopify API
        """
        # Extract rate limit info from headers
        if 'X-Shopify-Shop-Api-Call-Limit' in response.headers:
            current_limit = response.headers['X-Shopify-Shop-Api-Call-Limit']
            used, total = current_limit.split('/')
            self.rate_limit_remaining = int(total) - int(used)
            
            logger.debug(f"Rate limit: {used}/{total} calls used")
            
            # If we're close to the limit, wait
            if self.rate_limit_remaining < 5:
                wait_time = 2  # Wait 2 seconds
                logger.warning(f"Rate limit low ({self.rate_limit_remaining} remaining). Waiting {wait_time}s...")
                time.sleep(wait_time)
    
    @resilient_operation(
        operation_name="Shopify GraphQL request",
        max_attempts=4,
        min_wait=1.0,
        max_wait=20.0
    )
    def _make_request(self, query: str, variables: Dict = None) -> Dict[str, Any]:
        """
        Make a GraphQL request to Shopify.
        
        Args:
            query: GraphQL query string
            variables: Query variables
            
        Returns:
            Response data
            
        Raises:
            Exception: If request fails
        """
        try:
            # Prepare request payload
            payload = {
                'query': query,
                'variables': variables or {}
            }
            
            # Debug logging
            logger.debug(f"GraphQL Request - Query: {query[:200]}...")
            logger.debug(f"GraphQL Request - Variables: {json.dumps(variables or {}, indent=2)}")
            
            # Check rate limit before making request
            if self.rate_limit_remaining < 5:
                logger.warning(f"Shopify rate limit low ({self.rate_limit_remaining}), waiting 2s...")
                time.sleep(2)
            
            # Make request with robust session
            response = self.session.post(
                self.api_url,
                headers=self.headers,
                json=payload
            )
            
            # Handle rate limiting first
            self._handle_rate_limiting(response)
            
            # Check for specific Shopify error responses
            if response.status_code == 401:
                logger.error("Shopify API authentication failed - check access token")
                raise Exception("Shopify API authentication failed")
            elif response.status_code == 403:
                logger.error("Shopify API access forbidden - check API permissions")
                raise Exception("Shopify API access forbidden")
            elif response.status_code == 429:
                # Rate limiting - extract retry-after from headers
                retry_after = response.headers.get('Retry-After', '60')
                logger.warning(f"Shopify API rate limited. Retry after: {retry_after}s")
                raise RateLimitError("Shopify API rate limited", int(retry_after))
            elif response.status_code >= 500:
                # Server errors are retriable
                logger.warning(f"Shopify API server error: {response.status_code}")
                raise APIError(f"Shopify API server error: {response.status_code}")
            
            # Check for HTTP errors (will raise for 4xx/5xx status codes)
            try:
                response.raise_for_status()
            except requests.exceptions.HTTPError as e:
                if response.status_code in [500, 502, 503, 504]:
                    raise APIError(f"Shopify API server error: {e}")
                else:
                    raise Exception(f"Shopify API HTTP error: {e}")
            
            # Parse response safely
            try:
                data = response.json()
            except ValueError as e:
                logger.error(f"Failed to parse Shopify JSON response: {e}")
                logger.error(f"Response content: {response.text[:500]}...")
                raise APIError(f"Invalid JSON response from Shopify: {e}")
            
            # Check for GraphQL errors
            if 'errors' in data and data['errors']:
                error_messages = [error.get('message', 'Unknown error') for error in data['errors']]
                logger.error(f"GraphQL errors: {data['errors']}")
                
                # Check if any errors indicate retriable issues
                retriable_errors = ['timeout', 'throttled', 'internal', 'server error']
                is_retriable = any(
                    any(keyword in error.get('message', '').lower() for keyword in retriable_errors)
                    for error in data['errors']
                )
                
                if is_retriable:
                    raise APIError(f"Retriable GraphQL errors: {'; '.join(error_messages)}")
                else:
                    raise Exception(f"Non-retriable GraphQL errors: {'; '.join(error_messages)}")
            
            # Log successful request
            logger.debug(f"Shopify GraphQL request successful")
            
            # Return both data and extensions for comprehensive response handling
            return {
                'data': data.get('data', {}),
                'extensions': data.get('extensions', {}),
                'errors': data.get('errors', [])
            }
            
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            logger.warning(f"Shopify API connection error: {e}")
            raise APIError(f"Shopify API connection error: {e}")
            
        except requests.exceptions.RequestException as e:
            logger.error(f"Shopify API request failed: {e}")
            raise APIError(f"Shopify API request failed: {e}")
            
        except json.JSONDecodeError as e:
            logger.error(f"JSON decode error: {e}")
            raise APIError(f"Invalid JSON response from Shopify: {e}")
            
        except Exception as e:
            # Re-raise APIError and known exceptions
            if isinstance(e, (APIError, RateLimitError)):
                raise
            
            logger.error(f"Unexpected error in Shopify API call: {e}")
            raise
    
    def test_connection(self) -> bool:
        """
        Test the connection to Shopify API.
        
        Returns:
            True if connection successful, False otherwise
        """
        try:
            query = """
            query {
                shop {
                    name
                    id
                    myshopifyDomain
                }
            }
            """
            
            response = self._make_request(query)
            data = response['data']
            
            if 'shop' in data:
                shop_info = data['shop']
                logger.info(f"Successfully connected to Shopify shop: {shop_info.get('name')}")
                logger.info(f"Domain: {shop_info.get('myshopifyDomain')}")
                
                # Log cost information if available
                if 'extensions' in response and 'cost' in response['extensions']:
                    cost_info = response['extensions']['cost']
                    logger.info(f"Query cost: {cost_info.get('requestedQueryCost', 'N/A')}")
                
                return True
            else:
                logger.error("No shop data returned from Shopify")
                return False
                
        except Exception as e:
            logger.error(f"Connection test failed: {e}")
            return False
    
    def get_products(self, first: int = 50, after: str = None) -> Dict[str, Any]:
        """
        Get products from Shopify.
        
        Args:
            first: Number of products to fetch (max 250)
            after: Cursor for pagination
            
        Returns:
            Products data with pagination info
        """
        query = """
        query getProducts($first: Int!, $after: String) {
            products(first: $first, after: $after) {
                edges {
                    node {
                        id
                        title
                        handle
                        status
                        productType
                        tags
                        createdAt
                        updatedAt
                        featuredImage { url }
                        mf_unique_code: metafield(namespace: "product", key: "unique_code") { value }
                        mf_vendor: metafield(namespace: "product", key: "vendor") { value }
                        variants(first: 1) {
                            edges {
                                node {
                                    id
                                    sku
                                    barcode
                                    price
                                    inventoryQuantity
                                }
                            }
                        }
                        metafields(first: 10) {
                            edges {
                                node {
                                    namespace
                                    key
                                    value
                                }
                            }
                        }
                    }
                }
                pageInfo {
                    hasNextPage
                    hasPreviousPage
                    startCursor
                    endCursor
                }
            }
        }
        """
        
        variables = {'first': min(first, 250)}
        if after:
            variables['after'] = after
        
        response = self._make_request(query, variables)
        return response['data']
    
    def get_all_products(self) -> List[Dict[str, Any]]:
        """
        Get all products from Shopify with pagination.
        
        Returns:
            List of all products
        """
        all_products = []
        has_next_page = True
        after = None
        
        logger.info("Fetching all products from Shopify...")
        
        while has_next_page:
            try:
                data = self.get_products(first=250, after=after)
                
                if 'products' in data:
                    products = data['products']
                    
                    # Extract products from edges
                    for edge in products.get('edges', []):
                        all_products.append(edge['node'])
                    
                    # Check pagination
                    page_info = products.get('pageInfo', {})
                    has_next_page = page_info.get('hasNextPage', False)
                    after = page_info.get('endCursor')
                    
                    logger.info(f"Fetched {len(all_products)} products so far...")
                    
                    # Small delay to respect rate limits (slightly reduced)
                    time.sleep(0.05)
                else:
                    logger.error("No products data in response")
                    break
                    
            except Exception as e:
                logger.error(f"Error fetching products: {e}")
                break
        
        logger.info(f"Total products fetched: {len(all_products)}")
        return all_products
    
    def get_collections(self, first: int = 50, after: str = None) -> Dict[str, Any]:
        """
        Get collections from Shopify.
        
        Args:
            first: Number of collections to fetch (max 250)
            after: Cursor for pagination
            
        Returns:
            Collections data with pagination info
        """
        query = """
        query getCollections($first: Int!, $after: String) {
            collections(first: $first, after: $after) {
                edges {
                    node {
                        id
                        title
                        handle
                        description
                        updatedAt
                        ruleSet {
                            appliedDisjunctively
                            rules {
                                column
                                relation
                                condition
                            }
                        }
                    }
                }
                pageInfo {
                    hasNextPage
                    hasPreviousPage
                    startCursor
                    endCursor
                }
            }
        }
        """
        
        variables = {'first': min(first, 250)}
        if after:
            variables['after'] = after
        
        response = self._make_request(query, variables)
        return response['data']
    
    def get_all_collections(self) -> List[Dict[str, Any]]:
        """
        Get all collections from Shopify with pagination.
        
        Returns:
            List of all collections
        """
        all_collections = []
        has_next_page = True
        after = None
        
        logger.info("Fetching all collections from Shopify...")
        
        while has_next_page:
            try:
                data = self.get_collections(first=250, after=after)
                
                if 'collections' in data:
                    collections = data['collections']
                    
                    # Extract collections from edges
                    for edge in collections.get('edges', []):
                        all_collections.append(edge['node'])
                    
                    # Check pagination
                    page_info = collections.get('pageInfo', {})
                    has_next_page = page_info.get('hasNextPage', False)
                    after = page_info.get('endCursor')
                    
                    logger.info(f"Fetched {len(all_collections)} collections so far...")
                    
                    # Small delay to respect rate limits (slightly reduced)
                    time.sleep(0.05)
                else:
                    logger.error("No collections data in response")
                    break
                    
            except Exception as e:
                logger.error(f"Error fetching collections: {e}")
                break
        
        logger.info(f"Total collections fetched: {len(all_collections)}")
        return all_collections
    
    def get_product_by_handle(self, handle: str) -> Optional[Dict[str, Any]]:
        """
        Get a specific product by handle.
        
        Args:
            handle: Product handle
            
        Returns:
            Product data or None if not found
        """
        query = """
        query getProductByHandle($handle: String!) {
            productByHandle(handle: $handle) {
                id
                title
                handle
                status
                productType
                tags
                createdAt
                updatedAt
                variants(first: 1) {
                    edges {
                        node {
                            id
                            sku
                            barcode
                            price
                            inventoryQuantity
                        }
                    }
                }
                metafields(first: 10) {
                    edges {
                        node {
                            namespace
                            key
                            value
                        }
                    }
                }
            }
        }
        """
        
        try:
            data = self._make_request(query, {'handle': handle})
            return data.get('productByHandle')
        except Exception as e:
            logger.error(f"Error fetching product by handle '{handle}': {e}")
            return None
    
    def get_product_by_id(self, product_id: str) -> Optional[Dict[str, Any]]:
        """
        Get a specific product by ID.
        
        Args:
            product_id: Product ID (gid://shopify/Product/...)
            
        Returns:
            Product data or None if not found
        """
        query = """
        query getProductById($id: ID!) {
            product(id: $id) {
                id
                title
                handle
                status
                productType
                tags
                createdAt
                updatedAt
                variants(first: 1) {
                    edges {
                        node {
                            id
                            sku
                            barcode
                            price
                            inventoryQuantity
                        }
                    }
                }
                metafields(first: 10) {
                    edges {
                        node {
                            namespace
                            key
                            value
                        }
                    }
                }
            }
        }
        """
        
        try:
            data = self._make_request(query, {'id': product_id})
            return data.get('product')
        except Exception as e:
            logger.error(f"Error fetching product by ID '{product_id}': {e}")
            return None
    
    def get_product_meta_by_id(self, product_id: str) -> Optional[Dict[str, Any]]:
        """
        Fetch minimal product info by ID, including key metafields and first variant SKU.
        """
        query = """
        query getProductById($id: ID!) {
            product(id: $id) {
                id
                title
                mf_unique_code: metafield(namespace: "product", key: "unique_code") { value }
                mf_vendor: metafield(namespace: "product", key: "vendor") { value }
                variants(first: 1) {
                    edges { node { id sku } }
                }
            }
        }
        """
        try:
            data = self._make_request(query, {'id': product_id})
            return data.get('product')
        except Exception as e:
            logger.error(f"Error fetching product meta by ID '{product_id}': {e}")
            return None
    
    def get_collection_by_handle(self, handle: str) -> Optional[Dict[str, Any]]:
        """
        Get a specific collection by handle.
        
        Args:
            handle: Collection handle
            
        Returns:
            Collection data or None if not found
        """
        query = """
        query getCollectionByHandle($handle: String!) {
            collectionByHandle(handle: $handle) {
                id
                title
                handle
                description
                updatedAt
                productsCount { count }
            }
        }
        """
        
        try:
            data = self._make_request(query, {'handle': handle})
            return data.get('collectionByHandle')
        except Exception as e:
            logger.error(f"Error fetching collection by handle '{handle}': {e}")
            return None
    
    
    def get_cost_info(self, response: Dict[str, Any]) -> Dict[str, Any]:
        """
        Extract cost and throttle information from a GraphQL response.
        
        Args:
            response: GraphQL response with extensions
            
        Returns:
            Cost and throttle information
        """
        extensions = response.get('extensions', {})
        cost_info = extensions.get('cost', {})
        throttle_info = cost_info.get('throttleStatus', {})
        
        return {
            'requested_query_cost': cost_info.get('requestedQueryCost'),
            'actual_query_cost': cost_info.get('actualQueryCost'),
            'throttle_status': {
                'maximum_available': throttle_info.get('maximumAvailable'),
                'currently_available': throttle_info.get('currentlyAvailable'),
                'restore_rate': throttle_info.get('restoreRate')
            }
        }
    
    def get_rate_limit_info(self) -> Dict[str, Any]:
        """
        Get current rate limit information.
        
        Returns:
            Rate limit information
        """
        return {
            'remaining': self.rate_limit_remaining,
            'reset_time': self.rate_limit_reset_time,
            'api_url': self.api_url,
            'shop_domain': self.shop_domain
        }


# Example usage
if __name__ == "__main__":
    try:
        # Initialize client
        client = ShopifyGraphQLClient()
        
        # Test connection
        if client.test_connection():
            print("✅ Successfully connected to Shopify!")
            
            # Get rate limit info
            rate_info = client.get_rate_limit_info()
            print(f"Rate limit remaining: {rate_info['remaining']}")
            
            # Test fetching collections
            collections = client.get_all_collections()
            print(f"Found {len(collections)} collections:")
            for collection in collections[:5]:  # Show first 5
                print(f"  - {collection['title']} ({collection['handle']})")
            
            # Test fetching products (first 10)
            products_data = client.get_products(first=10)
            if 'products' in products_data:
                products = products_data['products']['edges']
                print(f"\nFound {len(products)} products (showing first 10):")
                for edge in products[:3]:  # Show first 3
                    product = edge['node']
                    print(f"  - {product['title']} ({product['handle']})")
            
        else:
            print("❌ Failed to connect to Shopify")
            
    except Exception as e:
        print(f"❌ Error: {e}")
