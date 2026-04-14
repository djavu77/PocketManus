import asyncio
import json
import logging
from typing import Optional

from browser_use import Browser as BrowserUseBrowser
from browser_use import BrowserConfig
from browser_use.browser.context import BrowserContext
from browser_use.dom.service import DomService
from pydantic import Field, field_validator
from pydantic_core.core_schema import ValidationInfo

from app.tool.base import BaseTool, ToolResult

_BROWSER_DESCRIPTION = """
Interact with a web browser to perform various actions such as navigation, element interaction,
content extraction, and tab management. Supported actions include:
- 'navigate': Go to a specific URL
- 'click': Click an element by index
- 'input_text': Input text into an element
- 'screenshot': Capture a screenshot
- 'get_html': Get page HTML content
- 'get_text': Get text content of page
- 'read_links': Get all links on the page
- 'list_elements': List clickable elements with indices
- 'get_page_info': Get detailed page information
- 'download_file': Download file directly from URL
- 'execute_js': Execute JavaScript code
- 'scroll': Scroll the page
- 'switch_tab': Switch to a specific tab
- 'new_tab': Open a new tab
- 'close_tab': Close the current tab
- 'refresh': Refresh the current page
"""


class BrowserUseTool(BaseTool):
    name: str = "browser_use"
    description: str = _BROWSER_DESCRIPTION
    parameters: dict = {
        "type": "object",
        "properties": {
            "action": {
                "type": "string",
                "enum": [
                    "navigate",
                    "click",
                    "input_text",
                    "screenshot",
                    "get_html",
                    "get_text",
                    "read_links",
                    "handle_pdf",
                    "get_page_info",
                    "download_file",
                    "execute_js",
                    "scroll",
                    "switch_tab",
                    "new_tab",
                    "close_tab",
                    "refresh",
                    "list_elements",
                ],
                "description": "The browser action to perform",
            },
            "url": {
                "type": "string",
                "description": "URL for 'navigate' or 'new_tab' actions",
            },
            "index": {
                "type": "integer",
                "description": "Element index for 'click' or 'input_text' actions",
            },
            "text": {"type": "string", "description": "Text for 'input_text' action"},
            "script": {
                "type": "string",
                "description": "JavaScript code for 'execute_js' action",
            },
            "scroll_amount": {
                "type": "integer",
                "description": "Pixels to scroll (positive for down, negative for up) for 'scroll' action",
            },
            "tab_id": {
                "type": "integer",
                "description": "Tab ID for 'switch_tab' action",
            },
            "download_url": {
                "type": "string",
                "description": "URL for 'download_file' action",
            },
        },
        "required": ["action"],
        "dependencies": {
            "navigate": ["url"],
            "click": ["index"],
            "input_text": ["index", "text"],
            "execute_js": ["script"],
            "switch_tab": ["tab_id"],
            "new_tab": ["url"],
            "scroll": ["scroll_amount"],
            "download_file": ["download_url"],
        },
    }

    lock: asyncio.Lock = Field(default_factory=asyncio.Lock)
    browser: Optional[BrowserUseBrowser] = Field(default=None, exclude=True)
    context: Optional[BrowserContext] = Field(default=None, exclude=True)
    dom_service: Optional[DomService] = Field(default=None, exclude=True)

    @field_validator("parameters", mode="before")
    def validate_parameters(cls, v: dict, info: ValidationInfo) -> dict:
        if not v:
            raise ValueError("Parameters cannot be empty")
        return v

    async def _ensure_browser_initialized(self) -> BrowserContext:
        """Ensure browser and context are initialized."""
        try:
            if self.browser is None:
                # Usar configuração do config.toml
                from app.config import config

                browser_config = config.browser_config

                # Configurar browser com base nas configurações
                browser_settings = BrowserConfig(
                    headless=browser_config.headless,
                    chrome_instance_path=(
                        browser_config.chrome_instance_path
                        if browser_config.chrome_instance_path
                        else None
                    ),
                    disable_security=browser_config.disable_security,
                    extra_chromium_args=browser_config.extra_chromium_args,
                )

                self.browser = BrowserUseBrowser(browser_settings)

            if self.context is None:
                self.context = await self.browser.new_context()
                # Verificar se o contexto foi criado corretamente
                if self.context is None:
                    raise Exception("Failed to create browser context")

                self.dom_service = DomService(await self.context.get_current_page())

            return self.context

        except Exception as e:
            # Tentar resetar o browser em caso de erro
            try:
                if self.context:
                    await self.context.close()
            except:
                pass
            try:
                if self.browser:
                    await self.browser.close()
            except:
                pass

            self.browser = None
            self.context = None
            self.dom_service = None

            raise Exception(f"Failed to initialize browser: {str(e)}")

    async def execute(
        self,
        action: str,
        url: Optional[str] = None,
        index: Optional[int] = None,
        text: Optional[str] = None,
        script: Optional[str] = None,
        scroll_amount: Optional[int] = None,
        tab_id: Optional[int] = None,
        **kwargs,
    ) -> ToolResult:
        """
        Execute a specified browser action.

        Args:
            action: The browser action to perform
            url: URL for navigation or new tab
            index: Element index for click or input actions
            text: Text for input action
            script: JavaScript code for execution
            scroll_amount: Pixels to scroll for scroll action
            tab_id: Tab ID for switch_tab action
            **kwargs: Additional arguments

        Returns:
            ToolResult with the action's output or error
        """
        async with self.lock:
            try:
                context = await self._ensure_browser_initialized()

                if action == "navigate":
                    if not url:
                        return ToolResult(error="URL is required for 'navigate' action")
                    await context.navigate_to(url)
                    return ToolResult(output=f"Navigated to {url}")

                elif action == "click":
                    if index is None:
                        return ToolResult(error="Index is required for 'click' action")
                    
                    if not isinstance(index, int) or index < 0:
                        return ToolResult(error=f"Invalid index: {index}. Index must be a non-negative integer.")

                    try:
                        # First check how many elements are available
                        element_count_js = """
                        (() => {
                            const elements = Array.from(document.querySelectorAll('a, button, input, select, [role="button"], [role="link"]'));
                            return elements.length;
                        })();
                        """
                        total_elements = await context.execute_javascript(element_count_js)
                        
                        if index >= total_elements:
                            return ToolResult(
                                error=f"Index {index} is out of bounds. Only {total_elements} clickable elements found. "
                                f"Please use an index between 0 and {total_elements - 1}."
                            )
                        
                        # First verify element exists AND is accessible using the same selector as list_elements
                        element_check = await context.execute_javascript(
                            f"(() => {{ const elements = Array.from(document.querySelectorAll('a, button, input, select, [role=\"button\"], [role=\"link\"]')).filter(el => el.offsetParent !== null && (el.tagName.toLowerCase() !== 'input' || el.type !== 'hidden')); return {{ exists: {index} < elements.length, element: elements[{index}] ? {{ tagName: elements[{index}].tagName, text: (elements[{index}].innerText || elements[{index}].textContent || '').substring(0, 50), visible: elements[{index}].offsetParent !== null }} : null }}; }})()"
                        )
                        
                        if not element_check.get('exists') or not element_check.get('element'):
                            # Get available elements for better feedback using the same logic as list_elements
                            available_elements = await context.execute_javascript(
                                "(() => { const elements = Array.from(document.querySelectorAll('a, button, input, select, [role=\"button\"], [role=\"link\"]')).filter(el => el.offsetParent !== null && (el.tagName.toLowerCase() !== 'input' || el.type !== 'hidden')); return elements.map((el, idx) => ({ index: idx, tagName: el.tagName, type: el.type || 'N/A', id: el.id || 'N/A', className: el.className || 'N/A', text: (el.innerText || el.textContent || '').substring(0, 50), href: el.href || 'N/A', visible: el.offsetParent !== null, clickable: true })).slice(0, 10); })()"
                            )

                            element_count = len(available_elements) if available_elements else 0
                            return ToolResult(
                                error=f"Element index {index} is not accessible. Found {element_count} accessible elements. "
                                f"Available elements (first 10): {available_elements}\n"
                                f"IMPORTANT: Use index between 0 and {element_count - 1}. "
                                f"Current page has {total_elements} total clickable elements."
                            )
                        
                        # Use JavaScript directly to click the element to avoid null issues
                        try:
                            click_result = await context.execute_javascript(
                                f"(() => {{ const elements = Array.from(document.querySelectorAll('a, button, input, select, [role=\"button\"], [role=\"link\"]')).filter(el => el.offsetParent !== null && (el.tagName.toLowerCase() !== 'input' || el.type !== 'hidden')); if ({index} >= elements.length) return {{ success: false, error: 'Index out of bounds' }}; const element = elements[{index}]; if (!element) return {{ success: false, error: 'Element is null' }}; try {{ element.click(); return {{ success: true, tagName: element.tagName, text: (element.innerText || element.textContent || '').substring(0, 50) }}; }} catch(e) {{ return {{ success: false, error: e.toString() }}; }} }})()"
                            )
                            
                            if click_result.get('success'):
                                tag_name = click_result.get('tagName', 'unknown')
                                element_text = click_result.get('text', '')
                                output = f"Clicked element at index {index} ({tag_name}) - {element_text}"
                                return ToolResult(output=output)
                            else:
                                # Get available elements for better feedback
                                available_elements = await context.execute_javascript(
                                    "(() => { const elements = Array.from(document.querySelectorAll('a, button, input, select, [role=\"button\"], [role=\"link\"]')).filter(el => el.offsetParent !== null && (el.tagName.toLowerCase() !== 'input' || el.type !== 'hidden')); return elements.map((el, idx) => ({ index: idx, tagName: el.tagName, type: el.type || 'N/A', id: el.id || 'N/A', className: el.className || 'N/A', text: (el.innerText || el.textContent || '').substring(0, 50), href: el.href || 'N/A', visible: el.offsetParent !== null, clickable: true })).slice(0, 10); })()"
                                )

                                element_count = len(available_elements) if available_elements else 0
                                return ToolResult(
                                    error=f"Failed to click element at index {index}: {click_result.get('error', 'Unknown error')}. "
                                    f"Found {element_count} accessible elements. "
                                    f"Available elements (first 10): {available_elements}\n"
                                    f"IMPORTANT: Use index between 0 and {element_count - 1}."
                                )
                        except Exception as js_error:
                            return ToolResult(
                                error=f"JavaScript error when clicking element at index {index}: {str(js_error)}"
                            )

                    except Exception as e:
                        return ToolResult(
                            error=f"Failed to click element at index {index}. Error: {str(e)}"
                        )

                elif action == "input_text":
                    if index is None or not text:
                        return ToolResult(
                            error="Index and text are required for 'input_text' action"
                        )

                    try:
                        # Create unified element list with consistent indexing
                        js_code = f'''
                        (() => {{
                            // Get all clickable elements (including inputs)
                            const allElements = Array.from(document.querySelectorAll('a, button, input, select, textarea, [role="button"], [role="link"], [contenteditable]')).filter(el => {{
                                return el.offsetParent !== null && (el.tagName.toLowerCase() !== 'input' || el.type !== 'hidden');
                            }});
                            
                            if ({index} >= allElements.length) return {{ success: false, error: 'Index out of bounds' }};
                            const element = allElements[{index}];
                            if (!element) return {{ success: false, error: 'Element is null' }};
                            
                            // Check if element is input/textarea
                            const isInput = element.tagName === 'INPUT' || element.tagName === 'TEXTAREA' || element.contentEditable === 'true';
                            if (!isInput) {{
                                // Find the first input element and suggest its index
                                const inputElements = allElements.filter(el => 
                                    el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.contentEditable === 'true'
                                );
                                const firstInputIndex = allElements.indexOf(inputElements[0]);
                                return {{ 
                                    success: false, 
                                    error: 'Element is not an input field', 
                                    elementType: element.tagName,
                                    suggestedInputIndex: firstInputIndex,
                                    availableInputs: inputElements.map((el, idx) => ({{
                                        unifiedIndex: allElements.indexOf(el),
                                        tagName: el.tagName,
                                        type: el.type || 'N/A',
                                        id: el.id || 'N/A',
                                        name: el.name || 'N/A',
                                        placeholder: el.placeholder || 'N/A'
                                    }})).slice(0, 5)
                                }};
                            }}
                            
                            try {{
                                element.focus();
                                element.value = `{text.replace('`', '\\`')}`;
                                element.dispatchEvent(new Event('input', {{ bubbles: true }}));
                                element.dispatchEvent(new Event('change', {{ bubbles: true }}));
                                return {{ 
                                    success: true, 
                                    tagName: element.tagName, 
                                    type: element.type || 'N/A',
                                    id: element.id || 'N/A',
                                    className: element.className || 'N/A',
                                    value: element.value,
                                    unifiedIndex: {index}
                                }};
                            }} catch(e) {{
                                return {{ success: false, error: e.toString() }};
                            }}
                        }})()
                        '''
                        input_result = await context.execute_javascript(js_code)
                        
                        if input_result.get('success'):
                            element_info = input_result
                            output = f"Input '{text}' into {element_info.get('tagName', 'unknown')} element (unified index {element_info.get('unifiedIndex', index)})"
                            if element_info.get('id'):
                                output += f" (id: {element_info.get('id')})"
                            return ToolResult(output=output)
                        else:
                            # Provide unified indexing feedback
                            error_msg = input_result.get('error', 'Unknown error')
                            element_type = input_result.get('elementType', 'Unknown')
                            suggested_index = input_result.get('suggestedInputIndex')
                            available_inputs = input_result.get('availableInputs', [])
                            
                            return ToolResult(
                                error=f"Element at unified index {index} ({element_type}) is not an input field. {error_msg}\n\n"
                                f"SUGGESTION: Use unified index {suggested_index} for the first input field.\n\n"
                                f"Available input elements (with unified indices):\n"
                            + '\n'.join([f"  Index {inp['unifiedIndex']}: {inp['tagName']}[{inp['type']}] - name='{inp['name']}' id='{inp['id']}' placeholder='{inp['placeholder']}'" 
                                       for inp in available_inputs]) +
                                f"\n\nIMPORTANT: Use 'list_elements' to see all elements with unified indices."
                            )
                    except Exception as js_error:
                        return ToolResult(
                            error=f"JavaScript error when inputting text at index {index}: {str(js_error)}"
                        )

                elif action == "screenshot":
                    screenshot = await context.take_screenshot(full_page=True)
                    return ToolResult(
                        output=f"Screenshot captured (base64 length: {len(screenshot)})",
                        system=screenshot,
                    )

                elif action == "get_html":
                    html = await context.get_page_html()
                    truncated = html[:2000] + "..." if len(html) > 2000 else html
                    return ToolResult(output=truncated)

                elif action == "get_text":
                    # Extrair texto completo incluindo elementos com navegação estruturada
                    script = """
                    (function() {
                        // Função para extrair texto estruturado da página
                        function getElementText(element) {
                            if (!element) return '';

                            // Pular elementos invisíveis
                            if (element.offsetParent === null) {
                                const style = window.getComputedStyle(element);
                                if (style.display === 'none' || style.visibility === 'hidden') {
                                    return '';
                                }
                            }

                            let text = '';

                            // Processar diferentes tipos de elementos
                            if (element.tagName === 'A') {
                                // Links: mostrar texto e URL
                                text = element.innerText.trim() + ' [' + element.href + ']';
                            } else if (element.tagName === 'BUTTON') {
                                // Botões: mostrar texto
                                text = 'BUTTON: ' + element.innerText.trim();
                            } else if (element.tagName === 'INPUT') {
                                // Inputs: mostrar tipo e valor/placeholder
                                const type = element.type || 'text';
                                const value = element.value || '';
                                const placeholder = element.placeholder || '';
                                text = 'INPUT[' + type + ']: ' + (value || placeholder || '(empty)');
                            } else if (element.tagName === 'SELECT') {
                                // Select: mostrar opção selecionada
                                const selectedOption = element.options[element.selectedIndex];
                                text = 'SELECT: ' + (selectedOption ? selectedOption.text : '(no selection)');
                            } else if (['H1', 'H2', 'H3', 'H4', 'H5', 'H6'].includes(element.tagName)) {
                                // Cabeçalhos: mostrar com formatação
                                text = element.tagName + ': ' + element.innerText.trim();
                            } else if (element.tagName === 'LI') {
                                // List items: mostrar com marcador
                                text = '• ' + element.innerText.trim();
                            } else {
                                // Outros elementos: mostrar texto normal
                                text = element.innerText.trim();
                            }

                            return text;
                        }

                        // Extrair texto de todos os elementos interativos e de navegação
                        const interactiveElements = document.querySelectorAll('a, button, input, select, h1, h2, h3, h4, h5, h6, li, [role="button"], [role="link"], [role="menuitem"]');
                        const elements = Array.from(interactiveElements);

                        // Ordenar elementos por posição na página
                        elements.sort((a, b) => {
                            const rectA = a.getBoundingClientRect();
                            const rectB = b.getBoundingClientRect();
                            return (rectA.top + rectA.left) - (rectB.top + rectB.left);
                        });

                        // Extrair texto de cada elemento
                        const extractedTexts = elements.map((element, index) => {
                            const text = getElementText(element);
                            return index + ': ' + text;
                        });

                        // Adicionar texto principal do corpo da página
                        const bodyText = document.body.innerText.trim();

                        // Combinar tudo
                        const result = {
                            page_title: document.title,
                            main_content: bodyText,
                            interactive_elements: extractedTexts,
                            total_elements: extractedTexts.length
                        };

                        return JSON.stringify(result, null, 2);
                    })();
                    """

                    result = await context.execute_javascript(script)
                    return ToolResult(output=result)

                elif action == "read_links":
                    links = await context.execute_javascript(
                        "document.querySelectorAll('a[href]').forEach((elem) => {if (elem.innerText) {console.log(elem.innerText, elem.href)}})"
                    )
                    return ToolResult(output=links)

                elif action == "handle_pdf":
                    # Ação específica para lidar com PDFs
                    return await self._handle_pdf_document(context)

                elif action == "get_page_info":
                    # Obter informações detalhadas da página incluindo se é PDF
                    return await self._get_page_info(context)

                elif action == "download_file":
                    # Download direto de arquivos
                    download_url = kwargs.get("download_url")
                    if not download_url:
                        return ToolResult(
                            error="download_url is required for 'download_file' action"
                        )

                    return await self._download_file(context, download_url)

                elif action == "execute_js":
                    if not script:
                        return ToolResult(
                            error="Script is required for 'execute_js' action"
                        )
                    try:
                        result = await context.execute_javascript(script)
                        return ToolResult(output=str(result))
                    except Exception as e:
                        # Tentar fornecer sugestões úteis baseadas no erro
                        error_msg = str(e)
                        if "Cannot read properties of null" in error_msg:
                            return ToolResult(
                                error=f"JavaScript error: Element not found. {error_msg}\n"
                                "Suggestion: Use 'get_page_info' to see available elements, "
                                "or try a more specific selector. "
                                "Check if the element exists on the current page."
                            )
                        elif "is not a function" in error_msg:
                            return ToolResult(
                                error=f"JavaScript error: Method not found. {error_msg}\n"
                                "Suggestion: Check if the method exists on the element. "
                                "Use 'get_page_info' to inspect element properties."
                            )
                        else:
                            return ToolResult(
                                error=f"JavaScript execution failed: {error_msg}\n"
                                "Suggestion: Check the script syntax and ensure "
                                "elements exist on the page."
                            )

                elif action == "scroll":
                    if scroll_amount is None:
                        return ToolResult(
                            error="Scroll amount is required for 'scroll' action"
                        )
                    await context.execute_javascript(
                        f"window.scrollBy(0, {scroll_amount});"
                    )
                    direction = "down" if scroll_amount > 0 else "up"
                    return ToolResult(
                        output=f"Scrolled {direction} by {abs(scroll_amount)} pixels"
                    )

                elif action == "switch_tab":
                    if tab_id is None:
                        return ToolResult(
                            error="Tab ID is required for 'switch_tab' action"
                        )
                    await context.switch_to_tab(tab_id)
                    return ToolResult(output=f"Switched to tab {tab_id}")

                elif action == "new_tab":
                    if not url:
                        return ToolResult(error="URL is required for 'new_tab' action")
                    await context.create_new_tab(url)
                    return ToolResult(output=f"Opened new tab with URL {url}")

                elif action == "close_tab":
                    await context.close_current_tab()
                    return ToolResult(output="Closed current tab")

                elif action == "list_elements":
                    # List all clickable elements with their indices
                    elements = await context.execute_javascript(
                        """
                        (() => {
                            const elements = Array.from(document.querySelectorAll('a, button, input, select, [role="button"], [role="link"]'));
                            return elements.map((el, idx) => ({
                                index: idx,
                                tagName: el.tagName,
                                type: el.type || 'N/A',
                                id: el.id || 'N/A',
                                className: el.className || 'N/A',
                                text: (el.innerText || el.textContent || '').substring(0, 80),
                                href: el.href || 'N/A',
                                visible: el.offsetParent !== null,
                                clickable: el.tagName.toLowerCase() !== 'input' || el.type !== 'hidden'
                            })).filter(el => el.visible && el.clickable);
                        })();
                    """
                    )
                    
                    if elements:
                        element_count = len(elements)
                        output = f"Found {element_count} clickable elements:\n\n"
                        for i, elem in enumerate(elements[:20]):  # Show first 20
                            clickable_status = "✓ CLICKABLE" if elem.get('clickable') and elem.get('visible') else "✗ NOT CLICKABLE"
                            output += f"{elem['index']}: {elem['tagName']} [{clickable_status}] - {elem['text'][:50]}...\n"
                        
                        if element_count > 20:
                            output += f"\n... and {element_count - 20} more elements"
                        
                        output += f"\n\nUse these indices with the 'click' action."
                    else:
                        output = "No clickable elements found on this page."
                    
                    return ToolResult(output=output)

                elif action == "refresh":
                    await context.refresh_page()
                    return ToolResult(output="Refreshed current page")

                else:
                    return ToolResult(error=f"Unknown action: {action}")

            except Exception as e:
                return ToolResult(error=f"Browser action '{action}' failed: {str(e)}")

    async def _handle_pdf_document(self, context) -> ToolResult:
        """Lida especificamente com documentos PDF"""
        try:
            # Verificar se estamos em uma página PDF
            pdf_info = await context.execute_javascript(
                """
                (() => {
                    // Verificar se é um PDF
                    const isPDF = document.contentType === 'application/pdf' ||
                                   document.URL.toLowerCase().includes('.pdf') ||
                                   document.title.toLowerCase().includes('.pdf') ||
                                   document.body.innerHTML.toLowerCase().includes('pdf');

                    // Tentar obter informações do PDF
                    let pdfContent = '';

                    if (isPDF) {
                        // Tentar extrair texto do PDF viewer
                        const viewer = document.querySelector('#viewer, #pdfViewer, .pdfViewer');
                        if (viewer) {
                            pdfContent = 'PDF Viewer detectado. Conteúdo pode não estar acessível diretamente.';
                        }

                        // Tentar obter texto do corpo (pode conter texto do PDF)
                        const bodyText = document.body.innerText || '';
                        if (bodyText) {
                            pdfContent = bodyText.substring(0, 2000); // Primeiros 2000 caracteres
                        }

                        // Verificar se há botões de download ou impressão
                        const downloadBtn = document.querySelector('button[title*="Download"], button[title*="Baixar"], a[href*="download"]');
                        const printBtn = document.querySelector('button[title*="Print"], button[title*="Imprimir"]');

                        return {
                            isPDF: isPDF,
                            content: pdfContent,
                            hasDownload: !!downloadBtn,
                            hasPrint: !!printBtn,
                            url: document.URL,
                            title: document.title
                        };
                    }

                    return {
                        isPDF: false,
                        content: document.body.innerText || '',
                        url: document.URL,
                        title: document.title
                    };
                })();
            """
            )

            pdf_data = json.loads(pdf_info) if isinstance(pdf_info, str) else pdf_info

            if pdf_data.get("isPDF"):
                return ToolResult(
                    output=f"PDF detectado: {pdf_data.get('title', 'Sem título')}\n"
                    f"Conteúdo: {pdf_data.get('content', 'Não foi possível extrair conteúdo')}\n"
                    f"URL: {pdf_data.get('url', '')}\n"
                    f"Botão download: {'Sim' if pdf_data.get('hasDownload') else 'Não'}\n"
                    f"Botão impressão: {'Sim' if pdf_data.get('hasPrint') else 'Não'}\n\n"
                    f"Sugestão: Use 'click' com o índice do botão de download ou tente 'navigate' com URL direta do PDF."
                )
            else:
                return ToolResult(
                    output=f"Esta não é uma página PDF. Tipo de conteúdo: {pdf_data.get('content', 'Desconhecido')[:200]}"
                )

        except Exception as e:
            return ToolResult(error=f"Erro ao processar PDF: {str(e)}")

    async def _get_page_info(self, context) -> ToolResult:
        """Obtém informações detalhadas da página"""
        try:
            page_info = await context.execute_javascript(
                """
                (() => {
                    return {
                        url: window.location.href,
                        title: document.title,
                        contentType: document.contentType || 'unknown',
                        isPDF: document.contentType === 'application/pdf' ||
                                document.URL.toLowerCase().includes('.pdf'),
                        hasPDFViewer: !!document.querySelector('#viewer, #pdfViewer, .pdfViewer'),
                        totalElements: document.querySelectorAll('*').length,
                        inputElements: document.querySelectorAll('input, textarea, select').length,
                        links: document.querySelectorAll('a[href]').length,
                        bodyTextLength: document.body.innerText ? document.body.innerText.length : 0
                    };
                })();
            """
            )

            info_data = (
                json.loads(page_info) if isinstance(page_info, str) else page_info
            )

            return ToolResult(
                output=f"Informações da página:\n"
                f"Título: {info_data.get('title', 'N/A')}\n"
                f"URL: {info_data.get('url', 'N/A')}\n"
                f"Tipo de conteúdo: {info_data.get('contentType', 'N/A')}\n"
                f"É PDF: {'Sim' if info_data.get('isPDF') else 'Não'}\n"
                f"Tem PDF Viewer: {'Sim' if info_data.get('hasPDFViewer') else 'Não'}\n"
                f"Total de elementos: {info_data.get('totalElements', 0)}\n"
                f"Campos de input: {info_data.get('inputElements', 0)}\n"
                f"Links: {info_data.get('links', 0)}\n"
                f"Comprimento do texto: {info_data.get('bodyTextLength', 0)} caracteres"
            )

        except Exception as e:
            return ToolResult(error=f"Erro ao obter informações da página: {str(e)}")

    async def _download_file(self, context, download_url: str) -> ToolResult:
        """Download direto de arquivos (PDFs, imagens, etc.)"""
        try:
            import os
            from urllib.parse import urlparse

            import requests

            # Validar URL
            if not download_url.startswith(("http://", "https://")):
                return ToolResult(error=f"Invalid URL format: {download_url}")

            # Obter nome do arquivo
            parsed_url = urlparse(download_url)
            filename = os.path.basename(parsed_url.path)

            if not filename:
                # Tentar extrair nome da URL ou usar nome padrão
                if "pdf" in download_url.lower():
                    filename = "downloaded_file.pdf"
                else:
                    filename = "downloaded_file"

            # Fazer download
            response = requests.get(download_url, timeout=30)
            response.raise_for_status()

            # Salvar arquivo na workspace (pasta downloads)
            from pathlib import Path

            # Obter workspace root do PocketManus
            workspace_root = Path(__file__).resolve().parent.parent
            downloads_dir = workspace_root / "PocketManus" / "downloads"

            # Criar pasta downloads se não existir
            downloads_dir.mkdir(exist_ok=True)

            save_path = downloads_dir / filename
            with open(save_path, "wb") as f:
                f.write(response.content)

            # Se for PDF, tentar extrair texto
            extracted_text = ""
            if filename.lower().endswith(".pdf"):
                try:
                    import PyPDF2

                    with open(save_path, "rb") as pdf_file:
                        reader = PyPDF2.PdfReader(pdf_file)
                        for page in reader.pages:
                            extracted_text += page.extract_text()

                    extracted_text = extracted_text[:2000]  # Primeiros 2000 caracteres

                except Exception as e:
                    extracted_text = f"Could not extract PDF text: {str(e)}"

            file_info = {
                "filename": filename,
                "size": len(response.content),
                "content_type": response.headers.get("content-type", "unknown"),
                "saved_to": save_path,
                "extracted_text": (
                    extracted_text[:500] if extracted_text else "No text extracted"
                ),
            }

            return ToolResult(
                output=f"File downloaded successfully!\n"
                f"Filename: {filename}\n"
                f"Size: {file_info['size']} bytes\n"
                f"Type: {file_info['content_type']}\n"
                f"Saved to: {save_path}\n"
                f"Extracted text preview: {file_info['extracted_text']}\n"
                f"{'='*50}\n"
                f"Full extracted text available if needed."
            )

        except requests.RequestException as e:
            return ToolResult(error=f"Failed to download file: {str(e)}")
        except Exception as e:
            return ToolResult(error=f"Error downloading file: {str(e)}")

    async def get_current_state(self) -> ToolResult:
        """Get the current browser state as a ToolResult."""
        async with self.lock:
            try:
                context = await self._ensure_browser_initialized()
                state = await context.get_state()
                state_info = {
                    "url": state.url,
                    "title": state.title,
                    "tabs": [tab.model_dump() for tab in state.tabs],
                    "interactive_elements": state.element_tree.clickable_elements_to_string(),
                }
                return ToolResult(output=json.dumps(state_info))
            except Exception as e:
                return ToolResult(error=f"Failed to get browser state: {str(e)}")

    async def cleanup(self):
        """Limpar recursos do browser"""
        if hasattr(self, "browser") and self.browser is not None:
            try:
                # Fechar context se existir (browser-use não tem is_closed())
                if hasattr(self, "context") and self.context:
                    try:
                        await self.context.close()
                    except Exception:
                        pass  # Context pode já estar fechado

                # Fechar browser se existir (browser-use não tem is_closed())
                if self.browser:
                    try:
                        await self.browser.close()
                    except Exception:
                        pass  # Browser pode já estar fechado

                self.browser = None
                self.context = None
                self.dom_service = None  # 修正变量名
            except Exception as e:
                logging.error(f"浏览器清理过程中出错: {str(e)}")

    def __del__(self):
        """在对象被销毁时尝试清理资源"""
        if hasattr(self, "browser") and self.browser is not None:
            try:
                # 检查是否有事件循环正在运行
                try:
                    loop = asyncio.get_running_loop()
                    if loop.is_running():
                        # 如果有循环在运行，记录警告并跳过(避免运行时错误)
                        logging.warning(
                            "事件循环正在运行，跳过浏览器清理。这可能会导致资源泄漏。"
                        )
                        return
                except RuntimeError:
                    # 没有事件循环在运行，可以创建新的
                    loop = asyncio.new_event_loop()
                    loop.run_until_complete(self.cleanup())
                    loop.close()
            except Exception as e:
                logging.error(f"浏览器资源清理失败: {str(e)}")
