"""
XBZ Product Transformer

This module transforms raw XBZ product data into a format suitable for Shopify.
It handles data cleaning, validation, error handling, and ensures no data is lost.
"""

import pandas as pd
import numpy as np
from typing import List, Dict, Optional, Tuple
from datetime import datetime
import re
import logging
from pathlib import Path
import os
from dotenv import load_dotenv
try:
    from src.utils.markup_calculator import MarkupCalculator
except ImportError:
    try:
        from utils.markup_calculator import MarkupCalculator
    except ImportError:
        # Fallback for relative import when running from src directory
        import sys
        from pathlib import Path
        sys.path.append(str(Path(__file__).parent.parent))
        from utils.markup_calculator import MarkupCalculator

# Set up logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ProductTransformer:
    """Transforms XBZ product data for Shopify integration."""
    
    def __init__(self):
        """Initialize the transformer."""
        load_dotenv()
        
        # AI functionality removed - using default values
        
        # Initialize markup calculator
        self.markup_calculator = MarkupCalculator()
        
        # Collection keyword mappings for collection assignment
        # Format: {collection_handle: [keywords]}
        self.collection_keywords = {
            'bloco-de-notas': [
                'bloco de notas', 'bloco', 'notas', 'notes', 'notepad', 'memo', 'post it', 'sticky note',
                'lembrete', 'anotação', 'anotacao', 
            ],
            'bolsa': [
                'bolsa', 'bag', 'handbag', 'tote', 'shoulder', 'mensageiro', 'messenger', 'crossbody'
            ],
            'bolsa-termica': [
                'bolsa termica', 'bolsa térmica', 'cooler bag', 'thermal bag', 'lancheira', 'bag térmica', 'bag termica', 'isolante', 'cooler'
            ],
            'cabo-usb': [
                'cabo usb', 'usb cable', 'cabo', 'lightning', 'type-c', 'type c', 'micro usb', 'carregador', 'charger', 'dados', 'data cable'
            ],
            'caderneta': [
                'caderneta', 'pocket notebook', 'moleskine', 'pequeno caderno', 'anotações', 'anotacoes', 'caderno', 'caderno de anotações'
            ],
            'caneta': [
                'caneta', 'pen', 'esferográfica', 'esferografica', 'ballpoint', 'gel pen', 'roller', 'tinteiro'
            ],
            'caneca': [
                'caneca', 'xícara', 'xicara', 'mug'
            ],
            'chaveiro': [
                'chaveiro', 'keychain', 'key ring', 'porta-chaves', 'porta chaves'
            ],
            'copo': [
                'copo', 'copos', 'cup', 'tumbler', 'travel cup', 'drinkware', 'copo inox', 'copo de inox', 'copo térmico inox', 'copo térmico de inox',
                'copo termico', 'copo térmico', 'long drink', 'shot', 'taça', 'taca', 'taça térmica', 'taça termica', 'porta copo'
            ],
            'fone': [
                'fone de ouvido', 'headphone', 'earphone', 'headset', 'auricular', 'earbuds', 'in-ear', 'over-ear', 'microfone', 'microphone', 'áudio', 'audio'
            ],
            'garrafa': [
                'garrafa', 'bottle', 'cantil', 'flask', 'água', 'agua', 'garrafa termica', 'garrafa térmica', 'refil', 'refill'
            ],
            'kit-churrasco': [
                'kit churrasco', 'churrasco', 'bbq', 'barbecue', 'faca', 'espetos', 'grelha'
            ],
            'mochila': [
                'mochila', 'backpack', 'laptop bag', 'school bag', 'daypack'
            ],
            'mousepad': [
                'mousepad', 'mouse pad', 'tapete mouse'
            ],
            'porta-cracha': [
                'porta crachá', 'porta-crachá', 'badge holder', 'lanyard', 'crachá', 'cracha'
            ],
            'power-bank': [
                'power bank', 'powerbank', 'bateria externa', 'carregador portátil', 'portable charger'
            ],
            'sacochila': [
                'sacochila', 'drawstring bag', 'gym sack', 'saco mochila'
            ],
            'sacola': [
                'sacola', 'shopping bag', 'eco bag', 'ecobag', 'bag'
            ],
            'squeeze': [
                'squeeze', 'sports bottle', 'garrafa esportiva'
            ],
            'suportes-de-celular': [
                'suporte celular', 'suporte de celular', 'phone holder', 'phone stand', 'ring holder', 'car mount', 'suporte veicular'
            ],
            'necessaire': [
                'necessaire', 'nécessaire', 'toiletry bag', 'cosmetic bag'
            ],
            'guarda-chuva': [
                'guarda-chuva', 'guarda chuva', 'umbrella', 'sombrinha', 'chuva', 'rain'
            ],
            'caixinha-de-som': [
                'caixinha de som', 'caixa de som', 'speaker', 'bluetooth speaker', 'alto-falante', 'alto falante', 'sound box', 'mini speaker', 'som portátil', 'som portatil'
            ],
            'cartonaria': [
                'cartonaria', 'cartonagem', 'paperboard', 'papel cartão', 'papel cartao', 'packaging', 'caixa'
            ],
            'diversos': ['produto', 'item', 'geral', 'general']
        }
        
        # Product type keyword mappings with scoring
        self.product_type_keywords = {
            'Caneca': {
                'primary': ['caneca', 'xícara', 'xicara', 'mug'],  # 20 points each
                'secondary': ['copo', 'cafe', 'café', 'chá', 'cha', 'bebida', 'drink', 'tumbler']  # 10 points each
            },
            'Garrafa': {
                'primary': ['garrafa', 'bottle', 'squeeze', 'cantil', 'flask'],
                'secondary': ['termica', 'térmica', 'thermal', 'isolante', 'vacuum', 'agua', 'água', 'water']
            },
            'Mochila': {
                'primary': ['mochila', 'backpack'],
                'secondary': ['escolar', 'laptop', 'notebook', 'computador']
            },
            'Bolsa térmica': {
                'primary': ['bolsa térmica', 'bolsa termica', 'thermal bag'],
                'secondary': ['isolante', 'cooler', 'refrigerador']
            },
            'Bolsa': {
                'primary': ['bolsa', 'bag', 'sacola'],
                'secondary': ['shoulder', 'tote', 'messenger', 'necessaire']
            },
            'KIT': {
                'primary': ['kit', 'set', 'conjunto'],
                'secondary': ['pack', 'combo', 'collection']
            },
            'Cabo USB': {
                'primary': ['cabo usb', 'usb cable', 'cabo'],
                'secondary': ['carregador', 'charger', 'sync', 'data']
            },
            'Caneta': {
                'primary': ['caneta', 'pen', 'esferográfica'],
                'secondary': ['marca-texto', 'lápis', 'lapiseira', 'highlighter', 'pencil']
            },
            'Chaveiro': {
                'primary': ['chaveiro', 'keychain'],
                'secondary': ['chave', 'key', 'porta-chaves']
            },
            'Fone': {
                'primary': ['fone', 'headphone', 'headset', 'earphone'],
                'secondary': ['auricular', 'bluetooth', 'wireless', 'audio']
            },
            'Power Bank': {
                'primary': ['power bank', 'powerbank'],
                'secondary': ['carregador portátil', 'bateria externa', 'portable charger']
            },
            'Mousepad': {
                'primary': ['mousepad', 'mouse pad'],
                'secondary': ['tapete mouse', 'pad']
            },
            'Porta-crachá': {
                'primary': ['porta-crachá', 'porta cracha', 'badge holder'],
                'secondary': ['identificação', 'id', 'crachá']
            },
            'Suporte': {
                'primary': ['suporte', 'stand', 'holder'],
                'secondary': ['apoio', 'base', 'support']
            },
            'Espelho': {
                'primary': ['espelho', 'mirror'],
                'secondary': ['reflexo', 'compacto', 'pocket']
            },
            'Cantil': {
                'primary': ['cantil', 'flask', 'porta whisky'],
                'secondary': ['bebida', 'drink', 'liquor']
            },
            'Abridor': {
                'primary': ['abridor', 'saca-rolhas', 'corkscrew'],
                'secondary': ['bottle opener', 'wine', 'vinho']
            },
            'Caderno': {
                'primary': ['caderno', 'notebook', 'agenda'],
                'secondary': ['bloco', 'diary', 'planner', 'anotação']
            },
            'Camiseta': {
                'primary': ['camiseta', 't-shirt', 'tshirt'],
                'secondary': ['camisa', 'polo', 'blusa', 'shirt', 'roupa']
            },
            'Chapéu': {
                'primary': ['chapéu', 'boné', 'cap'],
                'secondary': ['hat', 'gorra', 'aba']
            },
            'Relógio': {
                'primary': ['relógio', 'relogio', 'watch'],
                'secondary': ['time', 'tempo', 'digital', 'analógico']
            },
            'Calculadora': {
                'primary': ['calculadora', 'calculator'],
                'secondary': ['math', 'matemática', 'conta', 'número']
            },
            'Organizador': {
                'primary': ['organizador', 'organizer'],
                'secondary': ['porta-objetos', 'storage', 'compartimento']
            },
            'Luminária': {
                'primary': ['luminária', 'luminaria', 'lamp'],
                'secondary': ['luz', 'light', 'lanterna', 'led']
            },
            'Cooler': {
                'primary': ['cooler', 'refrigerador'],
                'secondary': ['ice', 'gelo', 'cold', 'frio']
            },
            'Guarda-chuva': {
                'primary': ['guarda-chuva', 'guarda chuva', 'umbrella'],
                'secondary': ['chuva', 'rain', 'proteção']
            }
        }
        
        # Tag keyword mappings with categories and scoring
        self.tag_keywords = {
            # Material tags (high relevance - 15 points)
            'inox': {
                'score': 15,
                'keywords': ['inox', 'metal', 'metálico', 'aço', 'aco', 'steel', 'stainless']
            },
            'plástico': {
                'score': 15,
                'keywords': ['plastico', 'plástico', 'acrilico', 'acrílico', 'plastic', 'polymer']
            },
            'cerâmica': {
                'score': 15,
                'keywords': ['ceramica', 'cerâmica', 'ceramic', 'porcelana', 'porcelain']
            },
            'vidro': {
                'score': 15,
                'keywords': ['vidro', 'glass', 'cristal', 'crystal']
            },
            'madeira': {
                'score': 15,
                'keywords': ['madeira', 'wood', 'mdf', 'bamboo', 'bambu']
            },
            'tecido': {
                'score': 15,
                'keywords': ['tecido', 'fabric', 'pano', 'cloth', 'textile', 'algodão', 'cotton']
            },
            
            # Feature tags (medium-high relevance - 12 points)
            'térmico': {
                'score': 12,
                'keywords': ['termica', 'térmica', 'thermal', 'isolante', 'insulated', 'vacuum']
            },
            'personalizado': {
                'score': 12,
                'keywords': ['personalizada', 'personalizado', 'custom', 'personalizacao', 'personalizável', 'customizable']
            },
            'executivo': {
                'score': 12,
                'keywords': ['executiva', 'executivo', 'business', 'profissional', 'corporate', 'elegante']
            },
            'premium': {
                'score': 12,
                'keywords': ['premium', 'luxo', 'deluxe', 'luxury', 'high-end', 'superior']
            },
            'colorido': {
                'score': 10,
                'keywords': ['colorida', 'colorido', 'multicolor', 'colored', 'vibrant', 'colors']
            },
            
            # Size tags (medium relevance - 8 points)
            'pequeno': {
                'score': 8,
                'keywords': ['pequeno', 'small', 'mini', 'compact', 'tiny']
            },
            'grande': {
                'score': 8,
                'keywords': ['grande', 'large', 'big', 'xl', 'extra large']
            },
            'médio': {
                'score': 8,
                'keywords': ['medio', 'médio', 'medium', 'regular', 'standard']
            },
            
            # Technology tags (medium relevance - 10 points)
            'bluetooth': {
                'score': 10,
                'keywords': ['bluetooth', 'wireless', 'sem fio', 'conexão']
            },
            'usb': {
                'score': 10,
                'keywords': ['usb', 'usb-c', 'micro usb', 'type-c']
            },
            'led': {
                'score': 10,
                'keywords': ['led', 'light', 'luz', 'iluminação']
            },
            
            # Quality/durability tags (medium relevance - 9 points)
            'resistente': {
                'score': 9,
                'keywords': ['resistente', 'durable', 'strong', 'durável', 'robust']
            },
            'impermeável': {
                'score': 9,
                'keywords': ['impermeavel', 'impermeável', 'waterproof', 'water resistant', 'à prova d\'água']
            },
            
            # Style tags (low-medium relevance - 6 points)
            'moderno': {
                'score': 6,
                'keywords': ['moderno', 'modern', 'contemporary', 'atual', 'trendy']
            },
            'clássico': {
                'score': 6,
                'keywords': ['classico', 'clássico', 'classic', 'traditional', 'tradicional']
            }
        }
        
        self.processed_products = []
        self.errors = []
        self.warnings = []
    
    def _calculate_keyword_score(self, text: str, keywords: List[str], base_score: int = 10) -> Tuple[int, List[str]]:
        """
        Calculate score for keyword matches using intelligent scoring.
        
        Args:
            text: Text to analyze (already lowercased)
            keywords: List of keywords to match
            base_score: Base score for exact matches
            
        Returns:
            Tuple of (total_score, matched_keywords_with_details)
        """
        import re
        total_score = 0
        matched_keywords = []
        
        for keyword in keywords:
            keyword_lower = keyword.lower()
            
            # Exact word boundary matching (full base score)
            word_boundary_pattern = rf'\b{re.escape(keyword_lower)}\b'
            exact_matches = len(re.findall(word_boundary_pattern, text))
            if exact_matches > 0:
                score = exact_matches * base_score
                total_score += score
                matched_keywords.append(f"{keyword}(exact:{exact_matches}x{base_score}={score})")
                continue
            
            # Substring matching (30% of base score)
            if keyword_lower in text:
                substring_matches = text.count(keyword_lower)
                score = substring_matches * int(base_score * 0.3)
                total_score += score
                matched_keywords.append(f"{keyword}(sub:{substring_matches}x{int(base_score * 0.3)}={score})")
        
        return total_score, matched_keywords
    
    def get_keyword_based_classification(self, name: str, description: str) -> Dict[str, str]:
        """
        Get product classification based on keywords from title and description.
        Uses the markup calculator's keyword matching for accurate product type detection.
        
        Args:
            name: Product name
            description: Product description
            
        Returns:
            Dictionary with 'product_type' and 'tags'
        """
        # Use markup calculator to determine product type
        markup_info = self.markup_calculator.get_markup_info("", name, description)
        matched_type = markup_info['matched_type']
        
        # Set product type based on markup calculator result
        if matched_type != "Default":
            product_type = matched_type
        else:
            # Fallback to intelligent keyword matching
            product_type = self._intelligent_product_type_classification(name, description)
        
        # Generate comprehensive tags based on keywords
        tags = self._generate_tags_from_keywords(name, description, product_type)
        
        return {
            'product_type': product_type,
            'tags': ', '.join(tags)
        }
    
    def get_collection_assignments(self, name: str, description: str) -> List[str]:
        """
        Determine which collection this product should belong to based on keywords.
        Uses improved keyword recognition with scoring to ensure each product 
        is assigned to exactly ONE collection (prevents duplicates).
        
        Args:
            name: Product name
            description: Product description
            
        Returns:
            List with exactly one collection handle (best match)
        """
        # Combine name and description for matching, normalize text
        text_to_analyze = f"{name} {description}".lower().strip()
        logger.debug(f"Collection analysis for: '{name}' | Text to analyze: '{text_to_analyze}'")
        
        # Collection scoring system: {collection_handle: score}
        collection_scores = {}
        
        # Define collection priority (higher priority = better match when scores are equal)
        collection_priority = {
            'caneca': 10,
            'bolsa-termica': 9,
            'copo': 9,
            'garrafa': 8,
            'squeeze': 8,
            'power-bank': 8,
            'fone': 6,
            'cabo-usb': 7,
            'mochila': 7,
            'bolsa': 6,
            'sacochila': 6,
            'sacola': 6,
            'mousepad': 5,
            'porta-cracha': 5,
            'caneta': 5,
            'bloco-de-notas': 4,
            'caderneta': 4,
            'suportes-de-celular': 4,
            'kit-churrasco': 3,
            'necessaire': 3,
            'guarda-chuva': 2,
            'caixinha-de-som': 7,
            'cartonaria': 2,
            'diversos': 0
        }
        
        # Calculate scores for each collection based on keyword matches
        for collection_handle, keywords in self.collection_keywords.items():
            score = 0
            matched_keywords = []
            exact_hit = False
            
            for keyword in keywords:
                keyword_lower = keyword.lower()
                
                # Exact word boundary matching (higher score)
                import re
                word_boundary_pattern = rf'\b{re.escape(keyword_lower)}\b'
                exact_matches = len(re.findall(word_boundary_pattern, text_to_analyze))
                if exact_matches > 0:
                    # Heavier weight for 'copo' to avoid bleed into 'fone'
                    if collection_handle == 'copo' and keyword_lower.startswith('copo'):
                        score += exact_matches * 14
                    else:
                        score += exact_matches * 10  # High score for exact word matches
                    exact_hit = True
                    matched_keywords.append(f"{keyword}(exact:{exact_matches})")
                    continue
                
                # Substring matching (lower score)
                if keyword_lower in text_to_analyze:
                    substring_matches = text_to_analyze.count(keyword_lower)
                    # Slightly boost copo substring weight to fight near-misses
                    if collection_handle == 'copo' and keyword_lower.startswith('copo'):
                        score += substring_matches * 5
                    elif collection_handle == 'fone':
                        # Make fone substring hits weak to avoid false positives
                        score += substring_matches * 1
                    else:
                        score += substring_matches * 3  # Lower score for substring matches
                    matched_keywords.append(f"{keyword}(sub:{substring_matches})")
            
            # For 'fone', require at least one exact audio-term hit; otherwise discard weak substring-only matches
            if collection_handle == 'fone' and not exact_hit:
                score = 0
            
            # Apply collection priority as tiebreaker
            priority_bonus = collection_priority.get(collection_handle, 0) * 0.1
            final_score = score + priority_bonus
            
            if score > 0:  # Only include collections that had keyword matches
                collection_scores[collection_handle] = final_score
                logger.debug(f"  ✓ Collection '{collection_handle}': score={final_score:.1f} (base:{score}, priority:{priority_bonus:.1f}) - matched: {matched_keywords}")
        
        # Additional disambiguation:
        # - Prefer 'copo' over 'fone' when both matched
        # - Prefer 'fone' over 'cabo-usb' if explicit audio terms matched and usb-only matches are weak
        if 'copo' in collection_scores and 'fone' in collection_scores and collection_scores.get('copo', 0) > 0:
            collection_scores['fone'] = 0
        if 'fone' in collection_scores and 'cabo-usb' in collection_scores:
            # If fone has an exact match (score likely >= 10) and cabo-usb is low (<10), prefer fone
            if collection_scores['fone'] >= 10 and collection_scores['cabo-usb'] < 10:
                collection_scores['cabo-usb'] = 0

        # Determine the BEST collection (highest score)
        best_collection = None
        if collection_scores:
            # Find collection with highest score
            best_collection = max(collection_scores.keys(), key=lambda x: collection_scores[x])
            best_score = collection_scores[best_collection]
            logger.info(f"Best collection for '{name}': '{best_collection}' (score: {best_score:.1f})")
        
        # Fallback: if no specific collection matches, use 'diversos' as default
        if not best_collection:
            best_collection = 'diversos'
            logger.debug(f"  → No keyword matches found, using fallback: 'diversos'")
        
        # Return exactly ONE collection (prevents duplicates)
        result = [best_collection]
        logger.info(f"Final collection assignment for '{name}': {result}")
        return result
    
    def _intelligent_product_type_classification(self, name: str, description: str) -> str:
        """
        Intelligent product type classification using scoring system.
        Uses the same advanced keyword matching logic as collections.
        
        Args:
            name: Product name
            description: Product description
            
        Returns:
            Best matching product type or empty string if no good match
        """
        # Combine name and description for matching, normalize text
        text_to_analyze = f"{name} {description}".lower().strip()
        logger.debug(f"Product type analysis for: '{name}' | Text to analyze: '{text_to_analyze}'")
        
        # Product type scoring system: {product_type: score}
        type_scores = {}
        
        # Calculate scores for each product type
        for product_type, keyword_groups in self.product_type_keywords.items():
            total_score = 0
            all_matched_keywords = []
            
            # Primary keywords (high score - 20 points)
            if 'primary' in keyword_groups:
                primary_score, primary_matches = self._calculate_keyword_score(
                    text_to_analyze, keyword_groups['primary'], base_score=20
                )
                total_score += primary_score
                all_matched_keywords.extend(primary_matches)
            
            # Secondary keywords (medium score - 10 points)
            if 'secondary' in keyword_groups:
                secondary_score, secondary_matches = self._calculate_keyword_score(
                    text_to_analyze, keyword_groups['secondary'], base_score=10
                )
                total_score += secondary_score
                all_matched_keywords.extend(secondary_matches)
            
            # Only include product types that had keyword matches
            if total_score > 0:
                type_scores[product_type] = total_score
                logger.debug(f"  ✓ Product type '{product_type}': score={total_score} - matched: {all_matched_keywords}")
        
        # Determine the BEST product type (highest score)
        best_product_type = ""
        if type_scores:
            # Find product type with highest score
            best_product_type = max(type_scores.keys(), key=lambda x: type_scores[x])
            best_score = type_scores[best_product_type]
            
            # Only return if score is significant (at least 6 points - one good secondary match)
            if best_score >= 6:
                logger.info(f"Best product type for '{name}': '{best_product_type}' (score: {best_score})")
            else:
                logger.debug(f"Product type score too low for '{name}': '{best_product_type}' (score: {best_score}) - using empty")
                best_product_type = ""
        
        if not best_product_type:
            logger.debug(f"  → No significant product type matches found for '{name}'")
        
        return best_product_type
    
    def _generate_tags_from_keywords(self, name: str, description: str, product_type: str) -> List[str]:
        """
        Generate intelligent tags based on keywords with scoring and relevance.
        Uses the same advanced keyword matching logic for precise tag selection.
        
        Args:
            name: Product name
            description: Product description
            product_type: Determined product type
            
        Returns:
            List of relevant tag strings (maximum 8 tags for quality)
        """
        # Combine name and description for matching, normalize text
        text_to_analyze = f"{name} {description}".lower().strip()
        logger.debug(f"Tag generation for: '{name}' | Text to analyze: '{text_to_analyze}'")
        
        # Tag scoring system: {tag: (score, matched_keywords)}
        tag_scores = {}
        
        # Calculate scores for each potential tag
        for tag_name, tag_config in self.tag_keywords.items():
            score, matched_keywords = self._calculate_keyword_score(
                text_to_analyze, tag_config['keywords'], base_score=tag_config['score']
            )
            
            if score > 0:  # Only include tags that had matches
                tag_scores[tag_name] = (score, matched_keywords)
                logger.debug(f"  ✓ Tag '{tag_name}': score={score} - matched: {matched_keywords}")
        
        # Sort tags by score (highest first) and select the best ones
        sorted_tags = sorted(tag_scores.items(), key=lambda x: x[1][0], reverse=True)
        
        # Select top tags (limit to prevent tag spam)
        selected_tags = []
        max_tags = 6  # Limit to 6 scored tags for quality over quantity
        
        for tag_name, (score, matches) in sorted_tags[:max_tags]:
            selected_tags.append(tag_name)
            logger.debug(f"  → Selected tag: '{tag_name}' (score: {score})")
        
        # Always add product type as tag if it exists and is meaningful
        if product_type and product_type.strip() and len(product_type.strip()) > 2:
            product_type_tag = product_type.lower().strip()
            if product_type_tag not in selected_tags:
                selected_tags.append(product_type_tag)
                logger.debug(f"  → Added product type tag: '{product_type_tag}'")
        
        # Always add default "produto" tag
        if "produto" not in selected_tags:
            selected_tags.append("produto")
        
        # Remove duplicates while preserving order, clean empty tags
        final_tags = []
        for tag in selected_tags:
            clean_tag = tag.strip()
            if clean_tag and clean_tag not in final_tags:
                final_tags.append(clean_tag)
        
        logger.info(f"Final tags for '{name}': {final_tags}")
        return final_tags
        
    def load_csv_data(self, csv_path: str) -> pd.DataFrame:
        """
        Load CSV data from file.
        
        Args:
            csv_path: Path to the CSV file
            
        Returns:
            pandas.DataFrame: Loaded data
        """
        try:
            logger.info(f"Loading data from {csv_path}")
            df = pd.read_csv(csv_path, encoding='utf-8')
            logger.info(f"Successfully loaded {len(df)} products")
            return df
        except Exception as e:
            logger.error(f"Error loading CSV file: {e}")
            raise
    
    def validate_required_fields(self, df: pd.DataFrame) -> List[str]:
        """
        Validate that required fields are present and not empty.
        
        Args:
            df: DataFrame to validate
            
        Returns:
            List of missing or invalid fields
        """
        required_fields = [
            'IdProduto', 'CodigoXbz', 'Nome', 'PrecoVenda', 
            'QuantidadeDisponivel', 'StatusConfiabilidade'
        ]
        
        missing_fields = []
        
        for field in required_fields:
            if field not in df.columns:
                missing_fields.append(f"Missing column: {field}")
            elif df[field].isna().all():
                missing_fields.append(f"All values are null in column: {field}")
        
        return missing_fields
    
    def clean_text_field(self, text: str) -> str:
        """
        Clean text fields by removing extra whitespace and normalizing.
        
        Args:
            text: Text to clean
            
        Returns:
            Cleaned text
        """
        if pd.isna(text) or text is None:
            return ""
        
        # Convert to string and strip whitespace
        text = str(text).strip()
        
        # Remove extra whitespace
        text = re.sub(r'\s+', ' ', text)
        
        # Remove control characters
        text = re.sub(r'[\x00-\x1f\x7f-\x9f]', '', text)
        
        return text
    
    def clean_price(self, price_str: str) -> Optional[float]:
        """
        Clean and convert price string to float.
        
        Args:
            price_str: Price as string (e.g., "12,43" or "12.43")
            
        Returns:
            Price as float or None if invalid
        """
        if pd.isna(price_str) or price_str is None:
            return None
        
        try:
            # Convert to string and clean
            price_str = str(price_str).strip()
            
            # Replace comma with dot for decimal separator
            price_str = price_str.replace(',', '.')
            
            # Remove currency symbols and extra characters
            price_str = re.sub(r'[^\d.-]', '', price_str)
            
            # Convert to float
            price = float(price_str)
            
            # Validate price is positive
            if price < 0:
                logger.warning(f"Negative price found: {price_str}")
                return None
                
            return price
            
        except (ValueError, TypeError) as e:
            logger.warning(f"Invalid price format: {price_str} - {e}")
            return None
    
    def clean_quantity(self, qty_str) -> int:
        """
        Clean and convert quantity to integer.
        
        Args:
            qty_str: Quantity as string or number
            
        Returns:
            Quantity as integer (0 if invalid)
        """
        if pd.isna(qty_str) or qty_str is None:
            return 0
        
        try:
            # Convert to string and clean
            qty_str = str(qty_str).strip()
            
            # Remove non-numeric characters except minus sign
            qty_str = re.sub(r'[^\d-]', '', qty_str)
            
            # Convert to int
            qty = int(float(qty_str))
            
            # Ensure non-negative
            return max(0, qty)
            
        except (ValueError, TypeError) as e:
            logger.warning(f"Invalid quantity format: {qty_str} - {e}")
            return 0
    
    def clean_dimensions(self, dimension) -> Optional[float]:
        """
        Clean dimension values (weight, height, width, depth).
        
        Args:
            dimension: Dimension value
            
        Returns:
            Cleaned dimension as float or None
        """
        if pd.isna(dimension) or dimension is None:
            return None
        
        try:
            # Convert to string and clean
            dim_str = str(dimension).strip()
            
            # Remove non-numeric characters except decimal point
            dim_str = re.sub(r'[^\d.]', '', dim_str)
            
            if not dim_str:
                return None
                
            # Convert to float
            dim = float(dim_str)
            
            # Ensure non-negative
            return max(0.0, dim) if dim >= 0 else None
            
        except (ValueError, TypeError) as e:
            logger.warning(f"Invalid dimension format: {dimension} - {e}")
            return None
    
    def clean_url(self, url: str) -> Optional[str]:
        """
        Clean and validate URL.
        
        Args:
            url: URL string
            
        Returns:
            Cleaned URL or None if invalid
        """
        if pd.isna(url) or url is None:
            return None
        
        url = str(url).strip()
        
        if not url or url == 'nan':
            return None
        
        # Basic URL validation
        if not (url.startswith('http://') or url.startswith('https://')):
            if url.startswith('www.'):
                url = 'https://' + url
            else:
                url = 'https://' + url
        
        return url
    
    def clean_image_url(self, image_url: str) -> Optional[str]:
        """
        Clean and validate image URL.
        
        Args:
            image_url: Image URL string
            
        Returns:
            Cleaned image URL or None if invalid
        """
        if pd.isna(image_url) or image_url is None:
            return None
        
        image_url = str(image_url).strip()
        
        if not image_url or image_url == 'nan':
            return None
        
        # Basic image URL validation
        if not (image_url.startswith('http://') or image_url.startswith('https://')):
            if image_url.startswith('cdn.'):
                image_url = 'https://' + image_url
            else:
                image_url = 'https://' + image_url
        
        return image_url
    
    def generate_shopify_handle(self, name: str, code: str) -> str:
        """
        Generate a Shopify-compatible handle from product name and code.
        
        Args:
            name: Product name
            code: Product code
            
        Returns:
            Shopify handle
        """
        # Use product code as base (like Shopify export)
        if code and str(code).strip() and str(code) != 'nan':
            base = str(code).strip()
        else:
            base = f"product-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        
        # Convert to lowercase
        handle = base.lower()
        
        # Replace spaces and special characters with hyphens
        handle = re.sub(r'[^a-z0-9-]', '-', handle)
        
        # Remove multiple consecutive hyphens
        handle = re.sub(r'-+', '-', handle)
        
        # Remove leading/trailing hyphens
        handle = handle.strip('-')
        
        # Ensure handle is not empty and has minimum length
        if not handle or len(handle) < 3:
            handle = f"product-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        
        # Ensure handle doesn't exceed Shopify's maximum length (255 characters)
        if len(handle) > 255:
            handle = handle[:255].rstrip('-')
        
        return handle
    
    
    def determine_product_status(self, qty: int, status_conf: str) -> str:
        """
        Determine product status for Shopify based on quantity and reliability.
        
        Args:
            qty: Available quantity
            status_conf: Status confidence string
            
        Returns:
            Product status ('active', 'draft', 'archived')
        """
        if qty <= 0:
            return 'draft'  # No stock, keep as draft
        
        if pd.isna(status_conf) or not status_conf:
            return 'active'  # Default to active if no status info
        
        status_lower = str(status_conf).lower()
        
        if 'confiável' in status_lower or 'confiable' in status_lower:
            return 'active'
        elif 'parcialmente' in status_lower or 'partial' in status_lower:
            return 'active'  # Still active but with warning
        else:
            return 'draft'  # Unknown status, keep as draft
    
    def _build_product_options(self, cor_principal: str, cor_secundaria: str) -> List[Dict]:
        """
        Build product options based on color information.
        
        Args:
            cor_principal: Primary color
            cor_secundaria: Secondary color
            
        Returns:
            List of option inputs
        """
        options = []
        
        if cor_principal:
            options.append({
                'name': 'Color',
                'values': [cor_principal]
            })
        
        if cor_secundaria and cor_secundaria != cor_principal:
            if options and options[0]['name'] == 'Color':
                options[0]['values'].append(cor_secundaria)
            else:
                options.append({
                    'name': 'Color',
                    'values': [cor_secundaria]
                })
        
        return options
    
    def _build_metafields(self, row: pd.Series, universal_product_id: str, markup_info: Dict, final_price: float, original_price: float, customization_value: float = 0.0) -> List[Dict]:
        """
        Build metafields for the product.
        
        Args:
            row: Original product data
            universal_product_id: Universal product ID
            markup_info: Markup calculation info
            final_price: Final price with markup
            original_price: Original price
            
        Returns:
            List of metafield inputs
        """
        metafields = []
        
        # Universal product ID
        metafields.append({
            'namespace': 'xbz',
            'key': 'universal_product_id',
            'value': universal_product_id,
            'type': 'single_line_text_field'
        })
        
        # Product identification metafields
        metafields.extend([
            {
                'namespace': 'product',
                'key': 'unique_code',
                'value': str(row.get('CodigoXbz', '')),
                'type': 'single_line_text_field'
            },
            {
                'namespace': 'product',
                'key': 'vendor',
                'value': 'XBZ',
                'type': 'single_line_text_field'
            }
        ])
        
        # XBZ specific data
        metafields.extend([
            {
                'namespace': 'xbz',
                'key': 'xbz_id',
                'value': str(row.get('IdProduto', '')),
                'type': 'single_line_text_field'
            },
            {
                'namespace': 'xbz',
                'key': 'xbz_code',
                'value': str(row.get('CodigoXbz', '')),
                'type': 'single_line_text_field'
            },
            {
                'namespace': 'xbz',
                'key': 'ncm',
                'value': str(row.get('Ncm', '')),
                'type': 'single_line_text_field'
            }
        ])
        
        # Markup information
        metafields.extend([
            {
                'namespace': 'pricing',
                'key': 'original_price',
                'value': str(original_price),
                'type': 'number_decimal'
            },
            {
                'namespace': 'pricing',
                'key': 'markup_value',
                'value': str(markup_info['markup_value']),
                'type': 'number_decimal'
            },
            {
                'namespace': 'pricing',
                'key': 'markup_matched_collection',
                'value': markup_info['matched_collection'],
                'type': 'single_line_text_field'
            },
            {
                'namespace': 'pricing',
                'key': 'final_price',
                'value': str(final_price),
                'type': 'number_decimal'
            },
            {
                'namespace': 'pricing',
                'key': 'customization_value',
                'value': str(customization_value),
                'type': 'number_decimal'
            }
        ])
        
        return metafields
    
    def transform_product(self, row: pd.Series) -> Dict:
        """
        Transform a single product row into Shopify format.
        
        Args:
            row: Product data row
            
        Returns:
            Transformed product dictionary
        """
        try:
            # Clean basic fields
            name = self.clean_text_field(row.get('Nome', ''))
            description = self.clean_text_field(row.get('Descricao', ''))
            code = self.clean_text_field(row.get('CodigoXbz', ''))
            sku = self.clean_text_field(row.get('CodigoComposto', ''))
            
            # Clean prices
            price = self.clean_price(row.get('PrecoVenda', 0))
            price_formatted = self.clean_text_field(row.get('PrecoVendaFormatado', ''))
            
            # Clean quantities
            qty = self.clean_quantity(row.get('QuantidadeDisponivel', 0))
            qty_principal = self.clean_quantity(row.get('QuantidadeDisponivelEstoquePrincipal', 0))
            
            # Clean dimensions
            weight = self.clean_dimensions(row.get('Peso', 0))
            height = self.clean_dimensions(row.get('Altura', 0))
            width = self.clean_dimensions(row.get('Largura', 0))
            depth = self.clean_dimensions(row.get('Profundidade', 0))
            
            # Clean URLs
            site_url = self.clean_url(row.get('SiteLink', ''))
            image_url = self.clean_image_url(row.get('ImageLink', ''))
            
            # Clean other fields
            web_tipo = self.clean_text_field(row.get('WebTipo', ''))
            web_subtipo = self.clean_text_field(row.get('WebSubTipo', ''))
            cor_principal = self.clean_text_field(row.get('CorWebPrincipal', ''))
            cor_secundaria = self.clean_text_field(row.get('CorWebSecundaria', ''))
            ncm = self.clean_text_field(row.get('Ncm', ''))
            status_conf = self.clean_text_field(row.get('StatusConfiabilidade', ''))
            
            # Generate Shopify-specific fields
            handle = self.generate_shopify_handle(name, code)
            product_status = self.determine_product_status(qty, status_conf)
            
            # Use keyword-based classification
            classification = self.get_keyword_based_classification(name, description)
            product_type = classification['product_type']
            tags = classification['tags']
            
            # Determine collection assignments based on keywords
            collection_handles = self.get_collection_assignments(name, description)
            
            # Calculate markup based on product type and fuzzy keywords (independent from collection allocation)
            assigned_collection = collection_handles[0] if collection_handles else 'diversos'
            markup_info = self.markup_calculator.get_markup_info(product_type, name, description)
            markup_value = markup_info['markup_value']
            matched_type = markup_info['matched_type']
            
            # Get customization value for logging and metafields
            customization_value = self.markup_calculator.get_customization_value(collection_handles)
            
            # Calculate final price with markup and customization value
            final_price = self.markup_calculator.calculate_final_price(
                base_price=price, 
                markup=markup_value, 
                product_type=product_type, 
                quantity=1,
                collection_handles=collection_handles
            )
            
            logger.info(f"Price calculation for '{name}': matched_type='{matched_type}' → markup={markup_value} → customization={customization_value} → final_price={final_price} (base: {price})")
            
            # Create universal product ID for cross-platform comparison and unique code for idempotency
            universal_product_id = f"XBZ_{code}" if code else f"XBZ_{row.get('IdProduto', 'unknown')}"
            unique_code = code if code else str(row.get('IdProduto', 'unknown'))
            
            # Build simplified product with only essential fields
            transformed_product = {
                # Essential fields only
                'title': name,
                'descriptionHtml': description,
                'productType': product_type,
                'status': 'ACTIVE',
                
                # Universal product ID for cross-platform comparison
                'universal_product_id': universal_product_id,
                
                # Unique code for idempotency
                'unique_code': unique_code,
                
                # Image
                'media': [{'originalSource': image_url}] if image_url else [],
                'featuredImage': {'originalSource': image_url} if image_url else None,
                
                # Price (in variant)
                'variants': [{
                    'title': 'Default Title',
                    'price': str(final_price),  # Final price with markup
                    'sku': sku,
                    'weight': weight,  # Weight in grams from XBZ Peso field
                    'height': height,  # Height from XBZ Altura field (for options)
                    'width': width,    # Width from XBZ Largura field (for options)
                    'depth': depth,    # Depth from XBZ Profundidade field (for options)
                    'inventoryQuantities': [{
                        'availableQuantity': qty_principal,  # QuantidadeDisponivelEstoquePrincipal → "Disponível"
                        'locationId': 'gid://shopify/Location/1'
                    }] if qty_principal > 0 else []
                }],
                
                # Processing metadata (for internal use)
                'processing_metadata': {
                    'original_row_index': row.name if hasattr(row, 'name') else None,
                    'processed_at': datetime.now().isoformat(),
                    'data_source': 'XBZ API',
                    'markup_info': markup_info,
                    'original_price': price,
                    'final_price': final_price,
                    'customization_value': customization_value,
                    'product_type': product_type,
                    'tags': tags,
                    'collection_handles': collection_handles,
                    'physical_dimensions': {
                        'weight': weight,
                        'height': height,
                        'width': width,
                        'depth': depth,
                    },
                    'original_urls': {
                        'site_link': site_url,
                        'image_link': image_url,
                    }
                }
            }
            
            return transformed_product
            
        except Exception as e:
            error_msg = f"Error transforming product {row.get('IdProduto', 'unknown')}: {e}"
            logger.error(error_msg)
            self.errors.append({
                'product_id': row.get('IdProduto', 'unknown'),
                'error': str(e),
                'row_data': row.to_dict()
            })
            return None
    
    def transform_products(self, df: pd.DataFrame) -> List[Dict]:
        """
        Transform all products in the DataFrame.
        
        Args:
            df: DataFrame containing product data
            
        Returns:
            List of transformed products
        """
        logger.info(f"Starting transformation of {len(df)} products")
        
        # Validate required fields
        missing_fields = self.validate_required_fields(df)
        if missing_fields:
            error_msg = f"Missing required fields: {missing_fields}"
            logger.error(error_msg)
            self.errors.append({'error': error_msg})
            return []
        
        # Reset index to ensure we have proper row numbers
        df = df.reset_index(drop=True)
        
        # Process each product
        transformed_products = []
        
        for index, row in df.iterrows():
            try:
                transformed_product = self.transform_product(row)
                if transformed_product:
                    transformed_products.append(transformed_product)
                else:
                    logger.warning(f"Failed to transform product at index {index}")
                    
            except Exception as e:
                error_msg = f"Unexpected error processing product at index {index}: {e}"
                logger.error(error_msg)
                self.errors.append({
                    'product_id': row.get('IdProduto', 'unknown'),
                    'error': str(e),
                    'row_index': index
                })
        
        logger.info(f"Successfully transformed {len(transformed_products)} products")
        logger.info(f"Encountered {len(self.errors)} errors")
        
        return transformed_products
    
    def get_transformation_summary(self) -> Dict:
        """
        Get a summary of the transformation process.
        
        Returns:
            Summary dictionary
        """
        return {
            'total_processed': len(self.processed_products),
            'total_errors': len(self.errors),
            'total_warnings': len(self.warnings),
            'success_rate': len(self.processed_products) / (len(self.processed_products) + len(self.errors)) * 100 if (len(self.processed_products) + len(self.errors)) > 0 else 0,
            'errors': self.errors,
            'warnings': self.warnings
        }
    
    def save_transformed_data(self, products: List[Dict], output_path: str) -> str:
        """
        Save transformed products to JSON file.
        
        Args:
            products: List of transformed products
            output_path: Output file path
            
        Returns:
            Actual output path
        """
        import json
        
        try:
            # Ensure output directory exists
            Path(output_path).parent.mkdir(parents=True, exist_ok=True)
            
            # Save as JSON
            with open(output_path, 'w', encoding='utf-8') as f:
                json.dump(products, f, indent=2, ensure_ascii=False, default=str)
            
            logger.info(f"Saved {len(products)} transformed products to {output_path}")
            return output_path
            
        except Exception as e:
            logger.error(f"Error saving transformed data: {e}")
            raise
    
    def process_csv_file(self, csv_path: str, output_path: str = None) -> Tuple[List[Dict], Dict]:
        """
        Complete processing pipeline for a CSV file.
        
        Args:
            csv_path: Path to input CSV file
            output_path: Path for output JSON file (optional)
            
        Returns:
            Tuple of (transformed_products, summary)
        """
        try:
            # Load data
            df = self.load_csv_data(csv_path)
            
            # Transform products
            transformed_products = self.transform_products(df)
            
            # Update processed products list
            self.processed_products = transformed_products
            
            # Save if output path provided
            if output_path:
                self.save_transformed_data(transformed_products, output_path)
            
            # Get summary
            summary = self.get_transformation_summary()
            
            return transformed_products, summary
            
        except Exception as e:
            logger.error(f"Error in processing pipeline: {e}")
            raise


# Example usage
if __name__ == "__main__":
    transformer = ProductTransformer()
    
    # Process the latest CSV file
    csv_path = "data/output/products-20250909_161116.csv"
    output_path = "data/output/transformed_products.json"
    
    try:
        products, summary = transformer.process_csv_file(csv_path, output_path)
        print(f"Transformation completed!")
        print(f"Processed: {summary['total_processed']} products")
        print(f"Errors: {summary['total_errors']}")
        print(f"Success rate: {summary['success_rate']:.2f}%")
        
        # Show sample of AI classification
        if products:
            sample = products[0]
            print(f"\nSample AI Classification:")
            print(f"Product: {sample['title']}")
            print(f"Type: {sample['product_type']}")
            print(f"Tags: {sample['tags']}")
            print(f"Universal ID: {sample['universal_product_id']}")
            
    except Exception as e:
        print(f"Transformation failed: {e}")
