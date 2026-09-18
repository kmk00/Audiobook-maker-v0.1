from csv import reader
import json

from fastapi import APIRouter, Form, UploadFile, File, HTTPException
from PIL import Image
import PyPDF2
from bs4 import BeautifulSoup 
import zipfile 
import re
import os
import cv2
import numpy as np
from pydantic import BaseModel
import easyocr


router = APIRouter(
    prefix="/audiobook_utils",
    tags=["audiobook_utils"],
    responses={404: {"description": "Not found"}},
)



easyocr_reader_en = None
easyocr_reader_jp = None
manga_ocr_model = None



def get_easyocr_en():
    global easyocr_reader_en
    if easyocr_reader_en is None:
        print("Ładowanie modelu EasyOCR (Angielski)...")
        easyocr_reader_en = easyocr.Reader(['en'], gpu=True)
    return easyocr_reader_en

def get_easyocr_ja():
    global easyocr_reader_jp
    if easyocr_reader_jp is None:
        print("Ładowanie modelu EasyOCR (Japoński)...")
        easyocr_reader_jp = easyocr.Reader(['ja', 'en'], gpu=True)
    return easyocr_reader_jp

def get_manga_ocr():
    global manga_ocr_model
    if manga_ocr_model is None:
        print("Ładowanie modelu manga-ocr (Japoński)...")
        from manga_ocr import MangaOcr
        manga_ocr_model = MangaOcr()
    return manga_ocr_model




def clean_extracted_text(text: str) -> str:
    # 1. Usuwanie znanych śmieci
    text = re.sub(r'Page\|\d+', '', text, flags=re.IGNORECASE)
    text = re.sub(r'Goldenagato\s*\|\s*(https?://)?mp4directs\.com', '', text, flags=re.IGNORECASE)
    reklama = r'Stay up to date On Light Novels by Downloading our mobile App\nZerobooks\nDownload all your Favourite Light Novels\nJnovels\.com'
    text = re.sub(reklama, '', text, flags=re.IGNORECASE)
    text = text.replace('\u0000', '')
    
    # Ujednolicenie znaków nowej linii
    text = text.replace('\r\n', '\n')
    
    # 2. Zabezpieczenie istniejących, jawnych akapitów (jeśli plik miał podwójne entery)
    text = re.sub(r'\n{2,}', ' __PARA__ ', text)
    
    # 3. INTELIGENTNE WYKRYWANIE AKAPITÓW Z PDF
    # Zasada A: Jeśli linia kończy się kropką, pytajnikiem, wykrzyknikiem lub cudzysłowem, 
    # a następna zaczyna od dużej litery lub cudzysłowu -> to jest nowy akapit.
    text = re.sub(r'([.!?\”\"\'’])\s*\n\s*([A-Z\”\"\'‘“])', r'\1 __PARA__ \2', text)
    
    # Zasada B: Jeśli jakakolwiek nowa linia zaczyna się od znaku dialogu (cudzysłowu),
    # wymuś nowy akapit (nawet jeśli poprzednia linia nie miała kropki, np. po tytule rozdziału).
    text = re.sub(r'\n\s*([\”\"\'‘“])', r' __PARA__ \1', text)
    
    # 4. Zniszcz wszystkie pozostałe, pojedyncze entery (sklejanie przerwanych zdań w środku akapitu z PDF)
    text = text.replace('\n', ' ')
    
    # 5. Zredukuj wszystkie wielokrotne spacje lub tabulacje do pojedynczej spacji
    text = re.sub(r'[ \t]+', ' ', text)
    
    # 6. Przywróć prawdziwe akapity jako idealne podwójne entery
    text = text.replace(' __PARA__ ', '\n\n')
    
    # Na koniec, upewnijmy się, że nie ma "potrójnych" enterów, które mogły powstać w procesie
    text = re.sub(r'\n{3,}', '\n\n', text)
    
    return text.strip()

@router.get("/test")
async def test_endpoint():
    return {"message": "Audiobook utils endpoint is working!"}

@router.post("/extract-text")
async def extract_text(file: UploadFile = File(...)):
    text = ""
    
    safe_filename = file.filename or ""
    extension = safe_filename.split('.')[-1].lower() if '.' in safe_filename else ""
    
    try:
        # --- TXT ---
        if extension == "txt":
            content = await file.read()
            text = content.decode("utf-8", errors="ignore")
            
        # --- PDF ---
        elif extension == "pdf":
            pdf_reader = PyPDF2.PdfReader(file.file)
            
            if pdf_reader.is_encrypted:
                try:
                    pdf_reader.decrypt('')
                except Exception:
                    pass 
                    
            for page in pdf_reader.pages:
                extracted = page.extract_text()
                if extracted:
                    text += extracted + "\n"
                    

        elif extension == "epub":

            with zipfile.ZipFile(file.file) as archive:
                for item in archive.namelist():
                    if item.lower().endswith(('.html', '.xhtml', '.htm')):
                        html_content = archive.read(item)
                        soup = BeautifulSoup(html_content, 'html.parser')
                        text += soup.get_text(separator='\n') + "\n"
            
        else:
            raise HTTPException(status_code=400, detail=f"Nieobsługiwany format pliku: {extension}")
            
        
        text = clean_extracted_text(text)
        print(f"Extracted text length: {len(text)} characters")
        return {"text": text}
        
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Błąd podczas przetwarzania pliku: {str(e)}")
        
    finally:
        file.file.close()
        
@router.post("/detect-bubbles")
async def detect_bubbles_endpoint(file: UploadFile = File(...), language: str = Form(...)):
    """ ETAP 1: Tylko znajduje dymki i zwraca ich koordynaty (bez czytania tekstu) """
    if not file.filename:
        raise HTTPException(status_code=400, detail="Brak pliku")

    contents = await file.read()
    nparr = np.frombuffer(contents, np.uint8)
    img_cv = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    
    if img_cv is None:
        raise HTTPException(status_code=400, detail="Niepoprawny format obrazu")

    img_height, img_width, _ = img_cv.shape
    reader = get_easyocr_en() if language == "en" else get_easyocr_ja()

    min_prob = 0.05 if language == "en" else 0.03
    results = reader.readtext(img_cv, paragraph=False)

    # 1. Wyciągamy sensowne ramki tekstu (EasyOCR zwraca też sporo śmieci)
    boxes = []
    for (bbox, text, prob) in results:
        if prob < min_prob:
            continue
        if not text or not text.strip():
            continue
        (tl, tr, br, bl) = bbox
        x_min = int(min(tl[0], bl[0]))
        y_min = int(min(tl[1], tr[1]))
        x_max = int(max(tr[0], br[0]))
        y_max = int(max(br[1], bl[1]))
        if (x_max - x_min) < 4 or (y_max - y_min) < 4:
            continue
        boxes.append((x_min, y_min, x_max, y_max))

    if not boxes:
        return {"status": "success", "blocks": []}

    # 2. Progi łączenia zależne od rozmiaru tekstu (a nie % całego obrazu).
    #    W obrębie jednego dymka odstępy między liniami są rzędu wysokości
    #    tekstu; między dymkami zwykle większe. Dzięki temu nie sklejamy
    #    sąsiednich dymków ani nie wciągamy obcego tekstu do ramki.
    heights = [b[3] - b[1] for b in boxes]
    median_h = float(np.median(heights)) or 1.0
    gap_y = median_h * 0.85   # pionowo: linie tego samego dymka
    gap_x = median_h * 0.5    # poziomo: tylko słowa jednej linii

    def _x_gap(a, b):
        if a[2] <= b[0]:
            return b[0] - a[2]
        if b[2] <= a[0]:
            return a[0] - b[2]
        return 0

    def _y_gap(a, b):
        if a[3] <= b[1]:
            return b[1] - a[3]
        if b[3] <= a[1]:
            return a[1] - b[3]
        return 0

    def _v_overlap(a, b):
        inter = min(a[3], b[3]) - max(a[1], b[1])
        mh = min(a[3] - a[1], b[3] - b[1])
        return inter / mh if mh > 0 else 0.0

    def _h_overlap(a, b):
        inter = min(a[2], b[2]) - max(a[0], b[0])
        mw = min(a[2] - a[0], b[2] - b[0])
        return inter / mw if mw > 0 else 0.0

    # 3. Klastrowanie (union-find):
    #    - ta sama linia (duży pionowy overlap + mały poziomy odstęp) -> słowa,
    #    - ten sam dymek (duży poziomy overlap + mały pionowy odstęp) -> linie.
    n = len(boxes)
    parent = list(range(n))

    def _find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def _union(i, j):
        ri, rj = _find(i), _find(j)
        if ri != rj:
            parent[rj] = ri

    for i in range(n):
        for j in range(i + 1, n):
            a, b = boxes[i], boxes[j]
            same_line = _v_overlap(a, b) > 0.5 and _x_gap(a, b) <= gap_x
            same_bubble = _h_overlap(a, b) > 0.3 and _y_gap(a, b) <= gap_y
            if same_line or same_bubble:
                _union(i, j)

    clusters: dict = {}
    for i in range(n):
        root = _find(i)
        clusters.setdefault(root, []).append(boxes[i])

    # 4. Finalne ramki dymków
    margin = max(4, int(median_h * 0.15))
    blocks = []
    for cluster in clusters.values():
        xs = [b[0] for b in cluster]
        ys = [b[1] for b in cluster]
        xe = [b[2] for b in cluster]
        ye = [b[3] for b in cluster]
        final_x_min = max(0, min(xs) - margin)
        final_y_min = max(0, min(ys) - margin)
        final_x_max = min(img_width, max(xe) + margin)
        final_y_max = min(img_height, max(ye) + margin)

        blocks.append({
            "id": f"box_{len(blocks)}",  # Unikalne ID do śledzenia we frontendzie
            "box": {
                "x": (final_x_min / img_width) * 100,
                "y": (final_y_min / img_height) * 100,
                "width": ((final_x_max - final_x_min) / img_width) * 100,
                "height": ((final_y_max - final_y_min) / img_height) * 100,
            }
        })

    # Sortowanie z góry na dół, od prawej do lewej (klasyczny japoński format)
    blocks = sorted(blocks, key=lambda b: (b["box"]["y"], -b["box"]["x"]))

    return {"status": "success", "blocks": blocks}

@router.post("/transcribe-bubbles")
async def transcribe_bubbles_endpoint(
    file: UploadFile = File(...), 
    language: str = Form(...),
    boxes_data: str = Form(...) # JSON ze sprawdzonymi ramkami z Frontendu
):
    """ ETAP 2: Otrzymuje zdjęcie + zatwierdzone ramki i wyciąga z nich tekst """
    if not file.filename:
        raise HTTPException(status_code=400, detail="Brak pliku")

    contents = await file.read()
    nparr = np.frombuffer(contents, np.uint8)
    img_cv = cv2.imdecode(nparr, cv2.IMREAD_COLOR)
    img_height, img_width, _ = img_cv.shape
    img_pil = Image.fromarray(cv2.cvtColor(img_cv, cv2.COLOR_BGR2RGB))
    
    try:
        user_boxes = json.loads(boxes_data)
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Zły format JSON dla ramek")

    results = []
    
    # Ładujemy model OCR tylko ten, który jest potrzebny
    if language == "ja":
        mocr = get_manga_ocr()
    else:
        reader = get_easyocr_en()
    
    for block in user_boxes:
        b_id = block["id"]
        box = block["box"] # x, y, width, height (w procentach!)
        
        # Przeliczamy procenty z powrotem na piksele
        x_min = int((box["x"] / 100) * img_width)
        y_min = int((box["y"] / 100) * img_height)
        x_max = int(((box["x"] + box["width"]) / 100) * img_width)
        y_max = int(((box["y"] + box["height"]) / 100) * img_height)
        
        if language == "ja":
            cropped_bubble = img_pil.crop((x_min, y_min, x_max, y_max))
            try:
                text = mocr(cropped_bubble)
            except Exception:
                text = "Błąd OCR"
        else:
            cropped_cv = img_cv[y_min:y_max, x_min:x_max]
            try:
                ocr_result = reader.readtext(cropped_cv, paragraph=True)
                text = " ".join([t for _, t in ocr_result]) if ocr_result else ""
            except Exception:
                text = "Błąd OCR"
                
        results.append({
            "id": b_id,
            "text": text
        })

    return {"status": "success", "transcriptions": results}