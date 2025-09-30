"""
Resilience utilities for robust API operations and error handling.

This module provides decorators and utilities for making API calls more resilient
to temporary failures, network issues, and other transient errors.
"""

import time
import logging
import functools
from typing import Callable, Any, Dict, List, Type, Union
from tenacity import (
    retry,
    stop_after_attempt,
    wait_exponential,
    retry_if_exception_type,
    before_sleep_log,
    after_log,
    RetryError
)
import requests
from requests.exceptions import (
    ConnectionError,
    Timeout,
    HTTPError,
    RequestException,
    ChunkedEncodingError,
    ContentDecodingError
)

# Configure logger
logger = logging.getLogger(__name__)


class APIError(Exception):
    """Custom exception for API-related errors that should trigger retries."""
    pass


class RateLimitError(Exception):
    """Exception for rate limit errors that need special handling."""
    def __init__(self, message: str, retry_after: int = None):
        super().__init__(message)
        self.retry_after = retry_after


# Define retriable HTTP status codes
RETRIABLE_HTTP_CODES = {
    429,  # Too Many Requests (rate limited)
    500,  # Internal Server Error
    502,  # Bad Gateway
    503,  # Service Unavailable
    504,  # Gateway Timeout
    520,  # Cloudflare: Web server returns an unknown error
    521,  # Cloudflare: Web server is down
    522,  # Cloudflare: Connection timed out
    523,  # Cloudflare: Origin is unreachable
    524,  # Cloudflare: A timeout occurred
}

# Define retriable exception types
RETRIABLE_EXCEPTIONS = (
    ConnectionError,
    Timeout,
    ChunkedEncodingError,
    ContentDecodingError,
    APIError,
    RateLimitError,
)


def is_retriable_http_error(exception: Exception) -> bool:
    """
    Check if an HTTP error is retriable based on status code.
    
    Args:
        exception: The exception to check
        
    Returns:
        True if the error should be retried, False otherwise
    """
    if isinstance(exception, HTTPError):
        if hasattr(exception, 'response') and exception.response is not None:
            return exception.response.status_code in RETRIABLE_HTTP_CODES
    return False


def is_retriable_exception(exception: Exception) -> bool:
    """
    Check if an exception is retriable.
    
    Args:
        exception: The exception to check
        
    Returns:
        True if the exception should be retried, False otherwise
    """
    return (
        isinstance(exception, RETRIABLE_EXCEPTIONS) or
        is_retriable_http_error(exception)
    )


def handle_rate_limit(exception: Exception) -> bool:
    """
    Special handling for rate limit errors.
    
    Args:
        exception: The exception to handle
        
    Returns:
        True if this is a rate limit error that should be retried
    """
    if isinstance(exception, RateLimitError):
        if exception.retry_after:
            logger.warning(f"Rate limited. Waiting {exception.retry_after} seconds before retry.")
            time.sleep(exception.retry_after)
        return True
    
    if isinstance(exception, HTTPError):
        if hasattr(exception, 'response') and exception.response is not None:
            if exception.response.status_code == 429:
                # Extract retry-after header if available
                retry_after = exception.response.headers.get('Retry-After', '60')
                try:
                    wait_time = int(retry_after)
                except (ValueError, TypeError):
                    wait_time = 60
                
                logger.warning(f"HTTP 429 Rate Limited. Waiting {wait_time} seconds before retry.")
                time.sleep(wait_time)
                return True
    
    return False


def api_retry(
    max_attempts: int = 3,
    min_wait: float = 1.0,
    max_wait: float = 10.0,
    multiplier: float = 2.0,
    additional_exceptions: tuple = ()
) -> Callable:
    """
    Decorator for retrying API calls with exponential backoff.
    
    Args:
        max_attempts: Maximum number of retry attempts
        min_wait: Minimum wait time between retries (seconds)
        max_wait: Maximum wait time between retries (seconds)
        multiplier: Exponential backoff multiplier
        additional_exceptions: Additional exception types to retry on
        
    Returns:
        Decorator function
    """
    
    # Combine default retriable exceptions with additional ones
    retry_exceptions = RETRIABLE_EXCEPTIONS + additional_exceptions
    
    def decorator(func: Callable) -> Callable:
        
        @retry(
            stop=stop_after_attempt(max_attempts),
            wait=wait_exponential(multiplier=multiplier, min=min_wait, max=max_wait),
            retry=retry_if_exception_type(retry_exceptions) | retry_if_exception_type(HTTPError),
            before_sleep=before_sleep_log(logger, logging.WARNING),
            after=after_log(logger, logging.INFO),
        )
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            try:
                return func(*args, **kwargs)
            except Exception as e:
                # Check for rate limiting first
                if handle_rate_limit(e):
                    raise  # Re-raise to trigger retry
                
                # Check if it's a retriable exception
                if is_retriable_exception(e):
                    logger.warning(f"Retriable error in {func.__name__}: {e}")
                    raise  # Re-raise to trigger retry
                
                # Non-retriable exception, don't retry
                logger.error(f"Non-retriable error in {func.__name__}: {e}")
                raise
        
        return wrapper
    return decorator


def robust_requests_session(
    timeout: tuple = (10, 30),  # (connect_timeout, read_timeout)
    max_retries: int = 3,
    backoff_factor: float = 0.5,
    pool_connections: int = 10,
    pool_maxsize: int = 10
) -> requests.Session:
    """
    Create a robust requests session with retry configuration.
    
    Args:
        timeout: Tuple of (connect_timeout, read_timeout) in seconds
        max_retries: Maximum number of retries for failed requests
        backoff_factor: Backoff factor for retries
        pool_connections: Number of connection pools
        pool_maxsize: Maximum size of each connection pool
        
    Returns:
        Configured requests.Session object
    """
    from urllib3.util.retry import Retry
    from requests.adapters import HTTPAdapter
    
    session = requests.Session()
    
    # Configure retry strategy
    retry_strategy = Retry(
        total=max_retries,
        read=max_retries,
        connect=max_retries,
        backoff_factor=backoff_factor,
        status_forcelist=list(RETRIABLE_HTTP_CODES),
        allowed_methods=["HEAD", "GET", "PUT", "DELETE", "OPTIONS", "TRACE", "POST"],
        raise_on_status=False
    )
    
    # Create adapter with retry strategy
    adapter = HTTPAdapter(
        max_retries=retry_strategy,
        pool_connections=pool_connections,
        pool_maxsize=pool_maxsize
    )
    
    # Mount adapter for both HTTP and HTTPS
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    
    # Set default timeout
    session.timeout = timeout
    
    return session


def safe_json_response(response: requests.Response) -> Dict[str, Any]:
    """
    Safely parse JSON response with error handling.
    
    Args:
        response: requests.Response object
        
    Returns:
        Parsed JSON data
        
    Raises:
        APIError: If response cannot be parsed as JSON or has error status
    """
    try:
        # Check for HTTP errors first
        response.raise_for_status()
        
        # Try to parse JSON
        try:
            return response.json()
        except ValueError as e:
            logger.error(f"Failed to parse JSON response: {e}")
            logger.error(f"Response content: {response.text[:500]}...")
            raise APIError(f"Invalid JSON response: {e}")
            
    except HTTPError as e:
        # Handle specific HTTP errors
        if response.status_code in RETRIABLE_HTTP_CODES:
            raise APIError(f"HTTP {response.status_code}: {response.text[:200]}")
        else:
            # Non-retriable HTTP error
            logger.error(f"Non-retriable HTTP error {response.status_code}: {response.text[:200]}")
            raise


def log_operation_metrics(func_name: str, start_time: float, success: bool, error: Exception = None):
    """
    Log operation metrics for monitoring and debugging.
    
    Args:
        func_name: Name of the function/operation
        start_time: Operation start time (from time.time())
        success: Whether the operation succeeded
        error: Exception if operation failed
    """
    duration = time.time() - start_time
    
    if success:
        # Log completion to file only (detailed logs), not console
        logger.debug(f"✅ {func_name} completed successfully in {duration:.2f}s")
    else:
        error_type = type(error).__name__ if error else "Unknown"
        # Errors should still show on console
        logger.error(f"❌ {func_name} failed after {duration:.2f}s - {error_type}: {error}")


def resilient_operation(
    operation_name: str = None,
    max_attempts: int = 3,
    min_wait: float = 1.0,
    max_wait: float = 10.0
) -> Callable:
    """
    Comprehensive decorator for resilient operations with logging and metrics.
    
    Args:
        operation_name: Name of the operation for logging
        max_attempts: Maximum retry attempts
        min_wait: Minimum wait between retries
        max_wait: Maximum wait between retries
        
    Returns:
        Decorator function
    """
    def decorator(func: Callable) -> Callable:
        op_name = operation_name or func.__name__
        
        @api_retry(max_attempts=max_attempts, min_wait=min_wait, max_wait=max_wait)
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            start_time = time.time()
            
            try:
                # Log to file only (detailed logs), not console
                logger.debug(f"🚀 Starting {op_name}...")
                result = func(*args, **kwargs)
                log_operation_metrics(op_name, start_time, success=True)
                return result
                
            except Exception as e:
                log_operation_metrics(op_name, start_time, success=False, error=e)
                raise
        
        return wrapper
    return decorator


def create_circuit_breaker(
    failure_threshold: int = 5,
    recovery_timeout: int = 60,
    expected_exception: Type[Exception] = Exception
):
    """
    Simple circuit breaker pattern implementation.
    
    Args:
        failure_threshold: Number of failures before circuit opens
        recovery_timeout: Time to wait before trying to close circuit
        expected_exception: Exception type that triggers the circuit
        
    Returns:
        Circuit breaker decorator
    """
    
    class CircuitBreaker:
        def __init__(self):
            self.failure_count = 0
            self.last_failure_time = None
            self.state = 'CLOSED'  # CLOSED, OPEN, HALF_OPEN
        
        def call(self, func, *args, **kwargs):
            if self.state == 'OPEN':
                if time.time() - self.last_failure_time > recovery_timeout:
                    self.state = 'HALF_OPEN'
                    logger.info(f"Circuit breaker for {func.__name__} moving to HALF_OPEN")
                else:
                    raise APIError(f"Circuit breaker OPEN for {func.__name__}")
            
            try:
                result = func(*args, **kwargs)
                
                if self.state == 'HALF_OPEN':
                    self.state = 'CLOSED'
                    self.failure_count = 0
                    logger.info(f"Circuit breaker for {func.__name__} CLOSED")
                
                return result
                
            except expected_exception as e:
                self.failure_count += 1
                self.last_failure_time = time.time()
                
                if self.failure_count >= failure_threshold:
                    self.state = 'OPEN'
                    logger.warning(f"Circuit breaker for {func.__name__} OPENED after {self.failure_count} failures")
                
                raise
    
    circuit_breaker = CircuitBreaker()
    
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            return circuit_breaker.call(func, *args, **kwargs)
        return wrapper
    
    return decorator


# Example usage and testing functions
if __name__ == "__main__":
    # Test the robust requests session
    session = robust_requests_session()
    
    @resilient_operation("test_api_call", max_attempts=3)
    def test_api_call():
        # This would be replaced with actual API call
        response = session.get("https://httpbin.org/status/500")
        return safe_json_response(response)
    
    try:
        result = test_api_call()
        print("API call succeeded:", result)
    except Exception as e:
        print("API call failed:", e)
