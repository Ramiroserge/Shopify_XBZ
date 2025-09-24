"""
Markup Calculator

This module handles markup calculations based on product types and names.
It provides fuzzy matching capabilities to determine the appropriate markup
for products based on their type, name, and description.
"""

import re
import unicodedata
from typing import Dict, Optional, Tuple, Any
from difflib import SequenceMatcher
import logging

logger = logging.getLogger(__name__)


class MarkupCalculator:
    """Calculates markup based on product type mappings."""
    
    def __init__(self):
        """Initialize the markup calculator with collection-based markup mappings."""
        # Precise collection-to-markup mapping (only these collections have explicit markups)
        # Keys use normalized handles similar to Shopify: lowercase, hyphenated, no accents
        self.collection_markup_map = {
            'bloco-de-notas': 1.9,
            'bolsa': 2.7,
            'bolsa-termica': 2.2,
            'cabo-usb': 1.6,
            'caderneta': 1.9,
            'caixinha': 2.3,
            'caneta': 1.6,
            'caneca': 1.9,
            'chaveiro': 1.6,
            'copo': 1.9,
            'fone': 2.2,
            'garrafa': 2.2,
            'kit-churrasco': 2.7,
            'mochila': 2.7,
            'mousepad': 1.6,
            'porta-cracha': 1.6,
            'power-bank': 2.2,
            'sacochila': 1.6,
            'sacola': 1.9,
            'squeeze': 1.9,
            'suporte-celular': 1.6,
            'necessaire': 2.5,
            'kit': 2.0,
            # Extra alias to be tolerant if used elsewhere
            'caixinha-de-som': 2.3,
        }
        
        # Legacy product type to collection mapping for backward compatibility
        self.type_to_collection_map = {
            'Bloco de notas': 'bloco-de-notas',
            'Bolsa': 'bolsa',
            'Bolsa térmica': 'bolsa-termica',
            'Cabo USB': 'cabo-usb',
            'Caderneta': 'caderneta',
            'Caixinha': 'caixinha',
            'Caneta': 'caneta',
            'Caneca': 'caneca',
            'Chaveiro': 'chaveiro',
            'Copo': 'copo',
            'Fone': 'fone',
            'Garrafa': 'garrafa',
            'Kit Churrasco': 'kit-churrasco',
            'Mochila': 'mochila',
            'Mousepad': 'mousepad',
            'Porta-crachá': 'porta-cracha',
            'Power Bank': 'power-bank',
            'Sacochila': 'sacochila',
            'Sacola': 'sacola',
            'Squeeze': 'squeeze',
            'Suporte celular': 'suporte-celular',
            'Necessaire': 'necessaire',
            'KIT': 'kit',
        }
        
        # Default markup for unknown collections
        self.default_markup = 2.0
        
        # Keywords for fuzzy matching (type -> list of keywords)
        self.type_keywords = {
            'Bloco de notas': ['bloco', 'notas', 'notebook', 'caderno', 'agenda'],
            'Bolsa': ['bolsa', 'bag', 'sacola', 'mala'],
            'Bolsa térmica': ['bolsa térmica', 'bolsa termica', 'thermal bag', 'térmica', 'termica'],
            'Cabo USB': ['cabo usb', 'usb', 'cabo', 'cable'],
            'Caderneta': ['caderneta', 'caderno', 'notebook', 'agenda'],
            'Caixinha': ['caixinha', 'caixa', 'box', 'container'],
            'Caneta': ['caneta', 'pen', 'esferográfica'],
            'Caneca': ['caneca', 'mug', 'copo', 'xícara', 'xicara'],
            'Chaveiro': ['chaveiro', 'keychain', 'chave'],
            'Copo': ['copo', 'cup', 'vidro', 'glass'],
            'Fone': ['fone', 'headphone', 'headset', 'earphone'],
            'Garrafa': ['garrafa', 'bottle', 'garrafa térmica', 'garrafa termica'],
            'Kit Churrasco': ['kit churrasco', 'churrasco', 'barbecue', 'bbq'],
            'Mochila': ['mochila', 'backpack', 'bolsa'],
            'Mousepad': ['mousepad', 'mouse pad', 'tapete'],
            'Porta-crachá': ['porta-crachá', 'porta cracha', 'badge', 'crachá'],
            'Power Bank': ['power bank', 'carregador', 'bateria'],
            'Sacochila': ['sacochila', 'sacola', 'bag'],
            'Sacola': ['sacola', 'bag', 'bolsa'],
            'Squeeze': ['squeeze', 'garrafa squeeze', 'squeeze bottle'],
            'Suporte celular': ['suporte celular', 'suporte', 'stand', 'celular'],
            'Necessaire': ['necessaire', 'necessário', 'kit'],
            'KIT': ['kit', 'set', 'conjunto'],
        }
    
    def calculate_markup_by_collection(self, collection_handle: str) -> Tuple[float, str]:
        """
        Calculate markup for a product based on its collection assignment.
        
        Args:
            collection_handle: The collection handle the product is assigned to
            
        Returns:
            Tuple of (markup_value, matched_collection)
        """
        if not collection_handle:
            logger.debug(f"No collection provided -> using default markup {self.default_markup}")
            return self.default_markup, "Default"
        
        # Normalize the collection handle to match our internal mapping format
        cleaned_collection = self._normalize_handle(collection_handle)
        
        # Check if collection exists in our markup map
        if cleaned_collection in self.collection_markup_map:
            markup = self.collection_markup_map[cleaned_collection]
            logger.debug(f"Collection markup found: {cleaned_collection} -> {markup}")
            return markup, cleaned_collection
        
        # If collection not found, use default
        logger.debug(f"Collection '{cleaned_collection}' not in markup map -> using default markup {self.default_markup}")
        return self.default_markup, "Default"
    
    def calculate_markup(self, product_type: str, name: str, description: str = "") -> Tuple[float, str]:
        """
        Calculate markup for a product based on its type, name, and description.
        
        Args:
            product_type: The product type from the system
            name: Product name
            description: Product description (optional)
            
        Returns:
            Tuple of (markup_value, matched_type)
        """
        # Clean inputs
        product_type = self._clean_text(product_type) if product_type else ""
        name = self._clean_text(name) if name else ""
        description = self._clean_text(description) if description else ""
        
        # First, try mapping product type to collection and get markup
        if product_type in self.type_to_collection_map:
            collection = self.type_to_collection_map[product_type]
            markup = self.collection_markup_map.get(collection, self.default_markup)
            logger.debug(f"Product type -> collection mapping: {product_type} -> {collection} -> {markup}")
            return markup, product_type
        
        # Try fuzzy matching with product type
        matched_type = self._fuzzy_match_type(product_type)
        if matched_type and matched_type in self.type_to_collection_map:
            collection = self.type_to_collection_map[matched_type]
            markup = self.collection_markup_map.get(collection, self.default_markup)
            logger.debug(f"Fuzzy type match found: {product_type} -> {matched_type} -> {collection} -> {markup}")
            return markup, matched_type
        
        # Try fuzzy matching with product name
        matched_type = self._fuzzy_match_name(name)
        if matched_type and matched_type in self.type_to_collection_map:
            collection = self.type_to_collection_map[matched_type]
            markup = self.collection_markup_map.get(collection, self.default_markup)
            logger.debug(f"Fuzzy name match found: {name} -> {matched_type} -> {collection} -> {markup}")
            return markup, matched_type
        
        # Try fuzzy matching with description
        if description:
            matched_type = self._fuzzy_match_name(description)
            if matched_type and matched_type in self.type_to_collection_map:
                collection = self.type_to_collection_map[matched_type]
                markup = self.collection_markup_map.get(collection, self.default_markup)
                logger.debug(f"Fuzzy description match found: {description} -> {matched_type} -> {collection} -> {markup}")
                return markup, matched_type
        
        # Default markup if no match found
        logger.debug(f"No match found for type='{product_type}', name='{name}' -> using default markup {self.default_markup}")
        return self.default_markup, "Default"
    
    def get_customization_value(self, collection_handles: list) -> float:
        """
        Get customization value based on product collections.
        
        Args:
            collection_handles: List of collection handles assigned to the product
            
        Returns:
            Customization value to add to the final price
        """
        # Customization values for each collection
        customization_map = {
            'bloco-de-notas': 1.00,
            'bolsa': 1.00,
            'bolsa-termica': 1.39,
            'cabo-usb': 1.39,
            'caderneta': 1.00,
            'caixinha-de-som': 1.39,
            'caneta': 1.39,
            'caneca': 1.39,
            'chaveiro': 1.39,
            'copo': 1.39,
            'fone': 1.39,
            'garrafa': 1.39,
            'kit-churrasco': 1.00,
            'mochila': 1.00,
            'mousepad': 1.69,
            'porta-cracha': 1.39,
            'power-bank': 1.39,
            'sacochila': 1.69,
            'sacola': 1.69,
            'squeeze': 1.39,
            'suporte-celular': 1.39,
            'necessaire': 1.00,
            'kit': 1.00,
            'guarda-chuva': 1.69,
        }
        
        # Default customization value if collection not found
        default_customization = 1.39
        
        if not collection_handles:
            logger.debug(f"No collections provided -> using default customization {default_customization}")
            return default_customization
        
        # Check each collection handle and return the first match
        for handle in collection_handles:
            if not handle:
                continue
                
            # Clean the handle (remove special characters, convert to lowercase)
            cleaned_handle = handle.strip().lower()
            
            if cleaned_handle in customization_map:
                customization_value = customization_map[cleaned_handle]
                logger.debug(f"Customization value found: {cleaned_handle} -> {customization_value}")
                return customization_value
        
        # If no collections match, use default
        logger.debug(f"No matching collections in {collection_handles} -> using default customization {default_customization}")
        return default_customization

    def calculate_final_price(self, base_price: float, markup: float, 
                            product_type: str = None, quantity: int = 1, 
                            collection_handles: list = None) -> float:
        """
        Calculate final price using markup formula plus customization value.
        
        Formula: (base_price * markup) + customization_value
        
        Args:
            base_price: Original price
            markup: Markup multiplier
            product_type: Not used (kept for compatibility)
            quantity: Not used (kept for compatibility)
            collection_handles: List of collection handles for customization value
            
        Returns:
            Final price with markup and customization applied
        """
        if base_price is None or base_price <= 0:
            return 0.0
        
        # Calculate price with markup
        price_with_markup = base_price * markup
        
        # Add customization value based on collections
        customization_value = self.get_customization_value(collection_handles or [])
        final_price = price_with_markup + customization_value
        
        logger.debug(f"Price calculation: {base_price} * {markup} + {customization_value} = {final_price}")
        
        return round(final_price, 2)
    
    def get_markup_info_by_collection(self, collection_handle: str) -> Dict[str, Any]:
        """
        Get complete markup information based on collection assignment.
        
        Args:
            collection_handle: The collection handle the product is assigned to
            
        Returns:
            Dictionary with markup information
        """
        markup, matched_collection = self.calculate_markup_by_collection(collection_handle)
        
        return {
            'markup_value': markup,
            'matched_type': matched_collection,  # Keep field name for compatibility
            'matched_collection': matched_collection,
            'is_default': matched_collection == "Default",
            'original_collection': collection_handle,
            'base_quantity': 1,
            'volume_discount_percentage': 0.0,
            'has_volume_discount': False
        }
    
    def get_markup_info(self, product_type: str, name: str = "", description: str = "", quantity: int = 1) -> Dict[str, Any]:
        """
        Get complete markup information.
        
        Args:
            product_type: Product type/category
            name: Product name (for fuzzy matching)
            description: Product description (for fuzzy matching)
            quantity: Not used (kept for compatibility)
            
        Returns:
            Dictionary with markup information
        """
        markup, matched_type = self.calculate_markup(product_type, name, description)
        
        return {
            'markup_value': markup,
            'matched_type': matched_type,
            'is_default': matched_type == "Default",
            'original_type': product_type,
            'original_name': name,
            'original_description': description,
            'base_quantity': 1,
            'volume_discount_percentage': 0.0,
            'has_volume_discount': False
        }
    
    def _clean_text(self, text: str) -> str:
        """
        Clean text for comparison by normalizing case and removing special characters.
        
        Args:
            text: Text to clean
            
        Returns:
            Cleaned text
        """
        if not text:
            return ""
        
        # Convert to lowercase
        text = text.lower().strip()
        
        # Remove special characters and normalize spaces
        text = re.sub(r'[^\w\s]', ' ', text)
        text = re.sub(r'\s+', ' ', text)
        
        return text.strip()

    def _normalize_handle(self, text: str) -> str:
        """
        Normalize a handle: lowercase, remove accents, convert non-alphanumerics to hyphens.
        """
        if not text:
            return ""
        text = text.strip().lower()
        text = ''.join(
            c for c in unicodedata.normalize('NFD', text)
            if unicodedata.category(c) != 'Mn'
        )
        text = re.sub(r'[^a-z0-9]+', '-', text)
        text = re.sub(r'-+', '-', text).strip('-')
        return text
    
    def _fuzzy_match_type(self, product_type: str) -> Optional[str]:
        """
        Perform fuzzy matching on product type.
        
        Args:
            product_type: Product type to match
            
        Returns:
            Matched type name or None
        """
        if not product_type:
            return None
        
        cleaned_type = self._clean_text(product_type)
        
        # Try exact match first
        for type_name in self.type_to_collection_map.keys():
            if self._clean_text(type_name) == cleaned_type:
                return type_name
        
        # Try partial match
        for type_name in self.type_to_collection_map.keys():
            cleaned_type_name = self._clean_text(type_name)
            if cleaned_type in cleaned_type_name or cleaned_type_name in cleaned_type:
                return type_name
        
        # Try similarity matching
        best_match = None
        best_ratio = 0.0
        
        for type_name in self.type_to_collection_map.keys():
            cleaned_type_name = self._clean_text(type_name)
            ratio = SequenceMatcher(None, cleaned_type, cleaned_type_name).ratio()
            
            if ratio > best_ratio and ratio > 0.6:  # 60% similarity threshold
                best_ratio = ratio
                best_match = type_name
        
        return best_match
    
    def _fuzzy_match_name(self, text: str) -> Optional[str]:
        """
        Perform fuzzy matching on product name or description using keywords.
        
        Args:
            text: Text to match against
            
        Returns:
            Matched type name or None
        """
        if not text:
            return None
        
        cleaned_text = self._clean_text(text)
        
        # Check for keyword matches
        for type_name, keywords in self.type_keywords.items():
            for keyword in keywords:
                cleaned_keyword = self._clean_text(keyword)
                
                # Exact keyword match
                if cleaned_keyword in cleaned_text:
                    return type_name
                
                # Partial keyword match
                if cleaned_keyword and cleaned_text:
                    ratio = SequenceMatcher(None, cleaned_keyword, cleaned_text).ratio()
                    if ratio > 0.7:  # 70% similarity threshold for keywords
                        return type_name
        
        return None
    
    
    def get_all_collections(self) -> Dict[str, float]:
        """
        Get all available collections and their markup values.
        
        Returns:
            Dictionary of collection_handle -> markup mappings
        """
        return self.collection_markup_map.copy()
    
    def get_all_types(self) -> Dict[str, float]:
        """
        Get all available product types and their markup values (legacy method).
        Now returns collection mappings converted to type format.
        
        Returns:
            Dictionary of type -> markup mappings
        """
        # Convert collection markups to type format for backward compatibility
        type_markups = {}
        for product_type, collection in self.type_to_collection_map.items():
            markup = self.collection_markup_map.get(collection, self.default_markup)
            type_markups[product_type] = markup
        return type_markups
    
    def add_custom_collection(self, collection_handle: str, markup: float) -> None:
        """
        Add a custom collection with its markup value.
        
        Args:
            collection_handle: Handle of the collection
            markup: Markup multiplier
        """
        self.collection_markup_map[collection_handle] = markup
        logger.info(f"Added custom collection '{collection_handle}' with markup {markup}")
    
    def update_collection_markup(self, collection_handle: str, new_markup: float) -> bool:
        """
        Update markup for an existing collection.
        
        Args:
            collection_handle: Handle of the collection
            new_markup: New markup multiplier
            
        Returns:
            True if updated, False if collection not found
        """
        if collection_handle in self.collection_markup_map:
            old_markup = self.collection_markup_map[collection_handle]
            self.collection_markup_map[collection_handle] = new_markup
            logger.info(f"Updated collection '{collection_handle}' markup from {old_markup} to {new_markup}")
            return True
        else:
            logger.warning(f"Collection '{collection_handle}' not found for update")
            return False
    
    def add_custom_type(self, type_name: str, markup: float) -> None:
        """
        Add a custom product type with its markup value (legacy method).
        
        Args:
            type_name: Name of the product type
            markup: Markup multiplier
        """
        # Add to type->collection mapping with a neutral default to trigger default markup
        self.type_to_collection_map[type_name] = 'default'
        logger.info(f"Added custom type '{type_name}' mapped to default markup")
    
    def update_markup(self, type_name: str, new_markup: float) -> bool:
        """
        Update markup for an existing product type (legacy method).
        
        Args:
            type_name: Name of the product type
            new_markup: New markup multiplier
            
        Returns:
            True if updated, False if type not found
        """
        if type_name in self.type_to_collection_map:
            collection = self.type_to_collection_map[type_name]
            return self.update_collection_markup(collection, new_markup)
        else:
            logger.warning(f"Type '{type_name}' not found for update")
            return False


