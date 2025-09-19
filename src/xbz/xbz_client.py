import requests
import logging
import time
from typing import List, Dict
from utils.resilience import (
    resilient_operation,
    robust_requests_session,
    safe_json_response,
    APIError,
    RateLimitError
)

# Configure logger
logger = logging.getLogger(__name__)

class XBZClient:

    def __init__(self, token: str, cnpj: str):
        self.token = token
        self.cnpj = cnpj
        self.base_url = "https://api.minhaxbz.com.br:5001/api/clientes"
        
        # Create robust session with retry mechanisms
        self.session = robust_requests_session(
            timeout=(10, 60),  # 10s connect, 60s read timeout for XBZ API
            max_retries=3,
            backoff_factor=1.0,
            pool_connections=5,
            pool_maxsize=10
        )
        
        logger.info(f"XBZ client initialized for CNPJ: {cnpj[:4]}****")

    @resilient_operation(
        operation_name="XBZ get_products",
        max_attempts=5,  # More attempts for critical operation
        min_wait=2.0,
        max_wait=30.0
    )
    def get_products(self) -> List[Dict]:
        """
        Get products from XBZ API with robust error handling and retries.
        
        Returns:
            List of product dictionaries
            
        Raises:
            APIError: For retriable API errors
            Exception: For non-retriable errors
        """
        url = f"{self.base_url}/GetListaDeProdutos"
        params = {
            "token": self.token,
            "cnpj": self.cnpj
        }
        
        try:
            logger.info(f"Requesting products from XBZ API: {url}")
            logger.debug(f"Request params: CNPJ={self.cnpj[:4]}****, token=***")
            
            response = self.session.get(url, params=params)
            
            # Handle specific XBZ API error responses
            if response.status_code == 401:
                logger.error("XBZ API authentication failed - check token and CNPJ")
                raise Exception("XBZ API authentication failed")
            elif response.status_code == 403:
                logger.error("XBZ API access forbidden - check permissions")
                raise Exception("XBZ API access forbidden")
            elif response.status_code == 404:
                logger.error("XBZ API endpoint not found")
                raise Exception("XBZ API endpoint not found")
            elif response.status_code == 429:
                # Rate limiting
                retry_after = response.headers.get('Retry-After', '60')
                logger.warning(f"XBZ API rate limited. Retry after: {retry_after}s")
                raise RateLimitError("XBZ API rate limited", int(retry_after))
            elif response.status_code >= 500:
                # Server errors are retriable
                logger.warning(f"XBZ API server error: {response.status_code}")
                raise APIError(f"XBZ API server error: {response.status_code}")
            
            # Parse response safely
            data = safe_json_response(response)
            
            # Validate response structure
            if not isinstance(data, list):
                logger.warning(f"Unexpected XBZ API response format: {type(data)}")
                if isinstance(data, dict) and 'error' in data:
                    error_msg = data.get('error', 'Unknown error')
                    logger.error(f"XBZ API returned error: {error_msg}")
                    raise Exception(f"XBZ API error: {error_msg}")
                
            logger.info(f"Successfully retrieved {len(data)} products from XBZ API")
            
            # Log sample product for debugging (without sensitive data)
            if data and len(data) > 0:
                sample_product = data[0]
                logger.debug(f"Sample product keys: {list(sample_product.keys())}")
            
            return data
            
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as e:
            logger.warning(f"XBZ API connection error: {e}")
            raise APIError(f"XBZ API connection error: {e}")
            
        except requests.exceptions.RequestException as e:
            logger.error(f"XBZ API request failed: {e}")
            raise APIError(f"XBZ API request failed: {e}")
            
        except Exception as e:
            # Re-raise APIError and known exceptions
            if isinstance(e, (APIError, RateLimitError)):
                raise
            
            # Log unexpected errors
            logger.error(f"Unexpected error in XBZ API call: {e}")
            raise
    
    def test_connection(self) -> bool:
        """
        Test connection to XBZ API.
        
        Returns:
            True if connection successful, False otherwise
        """
        try:
            logger.info("Testing XBZ API connection...")
            
            # Try to get a small sample of products
            products = self.get_products()
            
            if isinstance(products, list):
                logger.info(f"✅ XBZ API connection successful - found {len(products)} products")
                return True
            else:
                logger.error("❌ XBZ API connection test failed - unexpected response format")
                return False
                
        except Exception as e:
            logger.error(f"❌ XBZ API connection test failed: {e}")
            return False
