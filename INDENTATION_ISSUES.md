# Indentation Issues in product_loader.py

Based on the grep analysis, there appear to be indentation issues with `except` blocks on the following lines:

1. **Line 1323-1325**: The `except` block appears to have incorrect indentation
   - Located in the `_create_product_complete` method
   - Part of collection assignment logic

2. **Line 1326-1328**: Another `except` block with potential indentation issues
   - Also in the `_create_product_complete` method

Unfortunately, when attempting to fix these with search_replace, the tool reports that old_string and new_string are identical, suggesting either:
- The file content has changed since the last read
- The indentation is correct but there's a structural issue elsewhere
- There are tab/space mixing issues not visible in the display

## Recommendation

The file appears to have been corrupted during multiple edits. The safest approach would be to:
1. Manually review lines 1295-1345 in the `_create_product_complete` method
2. Ensure all `try`/`except` blocks are properly paired and indented
3. Check for any duplicate code blocks

The main issue seems to be in the collection assignment section of the `_create_product_complete` method.

