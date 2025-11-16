import os
import random
import logging
import time
import uuid
from io import BytesIO
from typing import Optional, Dict, Any, List
import numpy as np
import asyncio
import aiohttp
import requests
import json
from typing import Optional, Dict, Any, Union

import cv2
import aiofiles
from dotenv import load_dotenv
from aiogram import Bot, Dispatcher, types, F
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import Message, ReplyKeyboardRemove, InputFile
from aiogram.utils.keyboard import ReplyKeyboardBuilder, InlineKeyboardBuilder
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from PIL import Image, ImageDraw, ImageFont, ImageEnhance
from aiogram.types import BufferedInputFile, FSInputFile
from rembg import remove
import imageio
import string


load_dotenv() 
# Настройка логирования
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Создаем папки если не существуют
os.makedirs("temp", exist_ok=True)
os.makedirs("watermarks", exist_ok=True)

# Коллекции по умолчанию
DEFAULT_COLLECTIONS = [
    "ЦАО", "САО", "СВАО", "ВАО", "ЮВАО", 
    "ОАО", "ЮЗАО", "ЗАО", "СЗАО", "МО", "Без коллекции"
]

class WatermarkStates(StatesGroup):
    waiting_for_watermark_name = State()
    waiting_for_watermark_collection = State()
    waiting_for_watermark_image = State()
    waiting_for_watermark_size = State()  # Новое состояние для размера
    watermark_preview = State()
    processing_media = State()
    waiting_for_photo = State()
    waiting_for_watermark_selection = State()
    managing_collections = State()
    waiting_for_collection_name = State()


class MagicEraserAPI:
    """Класс для работы с API magiceraser.org для удаления водяных знаков"""
    
    def __init__(self):
        self.base_url = "https://api.magiceraser.org"
        self.cdn_url = "https://cdn.magiceraser.org"
        self.log_url = "https://pai-us.us-west-1.log.aliyuncs.com/logstores/web-magiceraser/track"
        
        # Генерируем UUID для отслеживания
        self.extension_uuid = str(uuid.uuid4())
        self.install_time = str(int(time.time()))
        
        # Заголовки как в реальном запросе
        self.headers = {
            'authority': 'api.magiceraser.org',
            'accept': '*/*',
            'accept-encoding': 'gzip, deflate, br, zstd',
            'accept-language': 'ru,en;q=0.9,uk;q=0.8',
            'content-type': 'multipart/form-data; boundary=----WebKitFormBoundaryH7HPc5VA33XkHyMA',
            'origin': 'https://magiceraser.org',
            'priority': 'u=1, i',
            'product-code': '067003',
            'product-serial': 'dee1e9b1-9606-4a39-9976-09edb1ec71bb',
            'referer': 'https://magiceraser.org/',
            'sec-ch-ua': '"Not)A;Brand";v="8", "Chromium";v="138", "YaBrowser";v="25.8", "Yowser";v="2.5"',
            'sec-ch-ua-mobile': '?0',
            'sec-ch-ua-platform': '"Windows"',
            'sec-fetch-dest': 'empty',
            'sec-fetch-mode': 'cors',
            'sec-fetch-site': 'same-site',
            'user-agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 YaBrowser/25.8.0.0 Safari/537.36',
        }
    
    def _generate_boundary(self):
        """Генерируем boundary как в WebKit"""
        return "----WebKitFormBoundary" + ''.join(random.choices(string.ascii_uppercase + string.digits, k=16))
    
    async def _send_tracking_event(self, event_category: str, event_operate: str, event_tag: str = "", 
                                 is_free: bool = True, is_odd: bool = False):
        """Отправляем событие для отслеживания"""
        try:
            payload = {
                "__logs__": [{
                    "extension_name": "remove_image_watermark",
                    "uuid": self.extension_uuid,
                    "install_time": self.install_time,
                    "event_time": str(int(time.time())),
                    "event_category": event_category,
                    "event_operate": event_operate,
                    "event_tag": event_tag,
                    "type": "chrome",
                    "language": "ru",
                    "url": "https://magiceraser.org/remove-watermark-from-image/",
                    "user_id": "undefined",
                    "event_isfree": str(is_free).lower(),
                    "isOdd": str(is_odd).lower()
                }]
            }
            
            async with aiohttp.ClientSession() as session:
                async with session.post(self.log_url, json=payload, timeout=10) as response:
                    if response.status == 200:
                        logger.info(f"Tracking event '{event_operate}' sent successfully")
                    else:
                        logger.warning(f"Tracking event failed: {response.status}")
                        
        except Exception as e:
            logger.error(f"Error sending tracking event: {e}")
    
    async def create_watermark_removal_job(self, image_path: str, output_format: str = "png") -> Optional[Dict]:
        """Создаем задачу на удаление водяного знака"""
        try:
            url = f"{self.base_url}/api/magiceraser/v2/ai-image-watermark-remove-auto/create-job"
            
            # Отправляем событие о начале загрузки
            await self._send_tracking_event("remove-watermark-auto", "upload_click")
            
            # Читаем файл
            async with aiofiles.open(image_path, "rb") as f:
                file_data = await f.read()
            
            # Получаем имя файла
            filename = os.path.basename(image_path)
            
            # Генерируем boundary
            boundary = self._generate_boundary()
            
            # Создаем multipart форму вручную
            multipart_data = []
            
            # Добавляем часть с файлом
            multipart_data.append(f"--{boundary}")
            multipart_data.append(f'Content-Disposition: form-data; name="original_image_file"; filename="{filename}"')
            multipart_data.append("Content-Type: image/jpeg")
            multipart_data.append("")
            multipart_data.append(file_data)
            
            # Добавляем часть с output_format
            multipart_data.append(f"--{boundary}")
            multipart_data.append('Content-Disposition: form-data; name="output_format"')
            multipart_data.append("")
            multipart_data.append(output_format)
            
            # Завершаем boundary
            multipart_data.append(f"--{boundary}--")
            multipart_data.append("")
            
            # Объединяем все части
            body = b"\r\n".join([part.encode('utf-8') if isinstance(part, str) else part for part in multipart_data])
            
            # Обновляем заголовки с правильным boundary
            headers = self.headers.copy()
            headers['Content-Type'] = f'multipart/form-data; boundary={boundary}'
            headers['Content-Length'] = str(len(body))
            
            logger.info("Creating watermark removal job...")
            
            async with aiohttp.ClientSession() as session:
                async with session.post(url, data=body, headers=headers, timeout=60) as response:
                    response_text = await response.text()
                    logger.info(f"Response status: {response.status}")
                    logger.info(f"Response text: {response_text}")
                    
                    if response.status == 200:
                        data = await response.json()
                        logger.info(f"Job creation response: {data}")
                        
                        if data.get('code') == 100000 and data.get('result'):
                            # Отправляем событие об успешной генерации
                            await self._send_tracking_event("remove-watermark-auto", "generate_success")
                            return data['result']
                        else:
                            logger.error(f"API error: {data.get('message', {}).get('en', 'Unknown error')}")
                            return None
                    else:
                        logger.error(f"Job creation failed: {response.status}, {response_text}")
                        return None
                        
        except Exception as e:
            logger.error(f"Error creating watermark removal job: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return None
    
    async def download_result(self, result_url: str, output_path: str) -> bool:
        """Скачиваем результат обработки"""
        try:
            logger.info(f"Downloading result from: {result_url}")
            
            # Используем отдельные заголовки для скачивания
            headers = {
                'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36',
                'Referer': 'https://magiceraser.org/',
            }
            
            async with aiohttp.ClientSession(headers=headers) as session:
                async with session.get(result_url, timeout=60) as response:
                    if response.status == 200:
                        content = await response.read()
                        async with aiofiles.open(output_path, 'wb') as f:
                            await f.write(content)
                        
                        # Отправляем событие об успешном скачивании
                        await self._send_tracking_event("remove-watermark-auto", "download_success")
                        
                        logger.info(f"Result downloaded successfully to: {output_path}")
                        return True
                    else:
                        logger.error(f"Download failed: {response.status}")
                        return False
                        
        except Exception as e:
            logger.error(f"Error downloading result: {e}")
            return False
    
    async def remove_watermark(self, image_path: str, output_path: str = None, output_format: str = "png") -> Optional[str]:
        """Основной метод для удаления водяного знака"""
        try:
            logger.info("Step 1: Creating watermark removal job...")
            job_result = await self.create_watermark_removal_job(image_path, output_format)
            
            if not job_result:
                logger.error("Failed to create watermark removal job")
                return None
            
            job_id = job_result.get('job_id')
            output_url = job_result.get('output_image_url')
            
            if not output_url:
                logger.error("No output URL in response")
                return None
            
            logger.info(f"Step 2: Downloading result (Job ID: {job_id})...")
            
            # Создаем путь для сохранения если не указан
            if output_path is None:
                filename = f"processed_{os.path.basename(image_path)}"
                if output_format == "png":
                    filename = os.path.splitext(filename)[0] + '.png'
                output_path = filename
            
            if await self.download_result(output_url, output_path):
                return output_path
            else:
                logger.error("Failed to download result")
                return None
                
        except Exception as e:
            logger.error(f"Error in remove_watermark: {e}")
            return None

class WatermarkBot:
    def __init__(self, token: str):
        self.bot = Bot(token=token)
        self.dp = Dispatcher()
        self.pxbee_api = MagicEraserAPI()
        self.setup_handlers()
        
        # Для хранения временных данных пользователя
        self.user_data = {}
        
        # Инициализация коллекций для пользователей
        self.init_user_collections()

    def init_user_collections(self):
        """Инициализация коллекций для всех пользователей"""
        if not os.path.exists("watermarks/collections.json"):
            base_structure = {"users": {}}
            with open("watermarks/collections.json", "w", encoding="utf-8") as f:
                json.dump(base_structure, f, ensure_ascii=False, indent=2)

    async def get_user_collections(self, user_id: int) -> Dict[str, List[str]]:
        """Получить коллекции пользователя"""
        try:
            with open("watermarks/collections.json", "r", encoding="utf-8") as f:
                data = json.load(f)
            
            user_data = data["users"].get(str(user_id), {})
            
            # Если у пользователя нет коллекций, создаем стандартные
            if not user_data:
                user_data = {"collections": {}}
                for collection_name in DEFAULT_COLLECTIONS:
                    user_data["collections"][collection_name] = []
                
                data["users"][str(user_id)] = user_data
                with open("watermarks/collections.json", "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
            
            return user_data["collections"]
        except Exception as e:
            logger.error(f"Error getting user collections: {e}")
            # Возвращаем стандартные коллекции при ошибке
            collections = {}
            for collection_name in DEFAULT_COLLECTIONS:
                collections[collection_name] = []
            return collections

    async def save_user_collections(self, user_id: int, collections: Dict[str, List[str]]):
        """Сохранить коллекции пользователя"""
        try:
            with open("watermarks/collections.json", "r", encoding="utf-8") as f:
                data = json.load(f)
            
            if str(user_id) not in data["users"]:
                data["users"][str(user_id)] = {"collections": {}}
            
            data["users"][str(user_id)]["collections"] = collections
            
            with open("watermarks/collections.json", "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"Error saving user collections: {e}")

    async def add_watermark_to_collection(self, user_id: int, watermark_name: str, collection_name: str):
        """Добавить ватермарку в коллекцию"""
        collections = await self.get_user_collections(user_id)
        
        if collection_name not in collections:
            collections[collection_name] = []
        
        if watermark_name not in collections[collection_name]:
            collections[collection_name].append(watermark_name)
        
        await self.save_user_collections(user_id, collections)

    async def remove_watermark_from_collection(self, user_id: int, watermark_name: str, collection_name: str):
        """Удалить ватермарку из коллекции"""
        collections = await self.get_user_collections(user_id)
        
        if collection_name in collections and watermark_name in collections[collection_name]:
            collections[collection_name].remove(watermark_name)
            await self.save_user_collections(user_id, collections)
            return True
        return False

    async def create_collection(self, user_id: int, collection_name: str):
        """Создать новую коллекцию"""
        collections = await self.get_user_collections(user_id)
        
        if collection_name not in collections:
            collections[collection_name] = []
            await self.save_user_collections(user_id, collections)
            return True
        return False

    async def delete_collection(self, user_id: int, collection_name: str):
        """Удалить коллекцию (только пользовательские, не стандартные)"""
        if collection_name in DEFAULT_COLLECTIONS:
            return False  # Нельзя удалять стандартные коллекции
            
        collections = await self.get_user_collections(user_id)
        
        if collection_name in collections:
            # Перемещаем ватермарки в "Без коллекции"
            if collections[collection_name]:
                for watermark_name in collections[collection_name]:
                    await self.add_watermark_to_collection(user_id, watermark_name, "Без коллекции")
            
            del collections[collection_name]
            await self.save_user_collections(user_id, collections)
            return True
        return False

    async def get_user_watermarks(self, user_id: int) -> Dict[str, bytes]:
        """Получить все ватермарки пользователя"""
        watermarks = {}
        user_folder = f"watermarks/{user_id}"
        
        if not os.path.exists(user_folder):
            return watermarks
            
        for filename in os.listdir(user_folder):
            if filename.endswith('.png'):
                name = filename[:-4]  # Убираем расширение .png
                file_path = os.path.join(user_folder, filename)
                async with aiofiles.open(file_path, "rb") as f:
                    watermarks[name] = await f.read()
                    
        return watermarks

    async def save_user_watermark(self, user_id: int, watermark_name: str, watermark: bytes, watermark_size: float = 0.15):
        """Сохранить ватермарку пользователя в файл вместе с размером"""
        user_folder = f"watermarks/{user_id}"
        os.makedirs(user_folder, exist_ok=True)
        
        file_path = os.path.join(user_folder, f"{watermark_name}.png")
        async with aiofiles.open(file_path, "wb") as f:
            await f.write(watermark)
        
        # Сохраняем размер ватермарки в отдельный файл метаданных
        metadata_path = os.path.join(user_folder, f"{watermark_name}.json")
        metadata = {"size": watermark_size}
        async with aiofiles.open(metadata_path, "w", encoding="utf-8") as f:
            await f.write(json.dumps(metadata, ensure_ascii=False))

    async def get_watermark_metadata(self, user_id: int, watermark_name: str) -> Dict[str, Any]:
        """Получить метаданные ватермарки (размер и другие параметры)"""
        metadata_path = f"watermarks/{user_id}/{watermark_name}.json"
        if os.path.exists(metadata_path):
            async with aiofiles.open(metadata_path, "r", encoding="utf-8") as f:
                content = await f.read()
                return json.loads(content)
        return {"size": 0.15}  # Значение по умолчанию

    async def delete_user_watermark(self, user_id: int, watermark_name: str) -> bool:
        """Удалить ватермарку пользователя"""
        file_path = f"watermarks/{user_id}/{watermark_name}.png"
        metadata_path = f"watermarks/{user_id}/{watermark_name}.json"
        
        if os.path.exists(file_path):
            os.remove(file_path)
            
        if os.path.exists(metadata_path):
            os.remove(metadata_path)
            
        # Удаляем ватермарку из всех коллекций
        collections = await self.get_user_collections(user_id)
        for collection_name in collections:
            if watermark_name in collections[collection_name]:
                collections[collection_name].remove(watermark_name)
        await self.save_user_collections(user_id, collections)
        
        return True

    async def get_watermark_names(self, user_id: int) -> List[str]:
        """Получить список названий ватермарок пользователя"""
        user_folder = f"watermarks/{user_id}"
        if not os.path.exists(user_folder):
            return []
            
        names = []
        for filename in os.listdir(user_folder):
            if filename.endswith('.png'):
                names.append(filename[:-4])
        return names

    async def convert_to_light_gray_watermark(self, image_bytes: bytes) -> bytes:
        """Преобразовать ватермарку в светло-серый хорошо видимый вид"""
        try:
            with Image.open(BytesIO(image_bytes)) as img:
                img = img.convert("RGBA")
                
                # Создаем новый изображение с белым цветом средней прозрачности
                light_watermark = Image.new("RGBA", img.size, (255, 255, 255, 255))  # Белый с хорошей видимостью
                
                # Используем альфа-канал оригинального изображения как маску
                if img.mode == 'RGBA':
                    alpha = img.split()[3]
                    # Усиливаем альфа-канал для лучшей видимости
                    alpha = alpha.point(lambda p: min(255, int(p * 1.2)))
                    light_watermark.putalpha(alpha)
                
                # Сохраняем результат
                output = BytesIO()
                light_watermark.save(output, format="PNG")
                return output.getvalue()
                
        except Exception as e:
            logger.error(f"Error converting to light gray: {e}")
            return image_bytes

    async def remove_background(self, image_bytes: bytes) -> bytes:
        """Удаление фона с защитой серого текста"""
        try:
            # Создаем временный файл для обработки
            with BytesIO() as output:
                with Image.open(BytesIO(image_bytes)) as img:
                    img = img.convert("RGBA")
                    pixels = img.load()
                    width, height = img.size
                    
                    # Анализируем цвета для определения фона
                    for y in range(height):
                        for x in range(width):
                            r, g, b, a = pixels[x, y]
                            
                            # Удаляем только белые и почти белые пиксели
                            if r > 220 and g > 220 and b > 220:
                                pixels[x, y] = (0, 0, 0, 0)
                            # Усиливаем серые пиксели (текст)
                            elif 50 < (r + g + b) // 3 < 200:
                                contrast = 1.5
                                gray = int((((r + g + b) / 3 / 255 - 0.5) * contrast + 0.5) * 255)
                                gray = max(50, min(200, gray))
                                pixels[x, y] = (gray, gray, gray, a)
                    
                    img.save(output, format="PNG")
                    return output.getvalue()
        except Exception as e:
            logger.error(f"Background removal error: {str(e)[:100]}")
            return image_bytes  # Возвращаем оригинал при ошибке

    async def apply_watermark_to_image(
        self, 
        image_bytes: bytes, 
        watermark_bytes: bytes,
        opacity: float = 0.88,
        scale: float = 0.15,  # Параметр размера ватермарки
    ) -> bytes:
        """Улучшенное наложение ватермарки с возможностью изменения размера"""
        try:
            image = Image.open(BytesIO(image_bytes)).convert("RGBA")
            
            # Преобразуем ватермарку в белый хорошо видимый вид
            watermark_bytes = await self.convert_to_light_gray_watermark(watermark_bytes)
            watermark = Image.open(BytesIO(watermark_bytes)).convert("RGBA")
            
            # Автоматический подбор размера на основе изображения и параметра scale
            base_size = min(image.width, image.height)
            watermark_size = max(int(base_size * scale), 50)  # Минимальный размер 50px
            
            # Масштабируем водяной знак
            watermark.thumbnail(
                (watermark_size, watermark_size),
                Image.LANCZOS
            )
            
            wm_width, wm_height = watermark.size
            
            if opacity < 1.0:
                alpha = watermark.split()[3]
                alpha = alpha.point(lambda p: min(255, int(p * opacity)))
                watermark.putalpha(alpha)
            
            # Создаем прозрачный слой для всех водяных знаков
            watermark_layer = Image.new("RGBA", image.size, (0, 0, 0, 0))
            
            # Параметры сетки для шахматного порядка
            spacing_x = int(wm_width * 2.5)  # Расстояние между водяными знаками
            spacing_y = int(wm_height * 2.5)
            
            # Увеличиваем количество рядов и колонок для полного покрытия
            num_cols = (image.width // spacing_x) + 2
            num_rows = (image.height // spacing_y) + 2
            
            # Создаем водяные знаки в шахматном порядке
            for row in range(num_rows):
                for col in range(num_cols):
                    # Шахматный порядок: смещение для нечетных рядов
                    if row % 2 == 0:
                        # Четные ряды
                        x_pos = col * spacing_x
                    else:
                        # Нечетные ряды - смещение на половину расстояния
                        x_pos = col * spacing_x + spacing_x // 2
                    
                    y_pos = row * spacing_y
                    
                    # Смещаем сетку так, чтобы она покрывала все изображение
                    x_pos = x_pos - spacing_x // 2
                    
                    # Проверяем, чтобы не выходило за границы
                    if x_pos < -wm_width or x_pos > image.width or y_pos < -wm_height or y_pos > image.height:
                        continue
                    
                    watermark_layer.paste(watermark, (x_pos, y_pos), mask=watermark)

                    y_pos = y_pos - spacing_y // 4
            
            # Накладываем слой с водяными знаками на исходное изображение
            result = Image.alpha_composite(image, watermark_layer)
            
            output = BytesIO()
            result.save(output, format="PNG")
            return output.getvalue()
            
        except Exception as e:
            logger.error(f"Error applying watermark: {e}")
            raise

    def setup_handlers(self):
        # Команды
        self.dp.message.register(self.start_handler, Command("start"))
        self.dp.message.register(self.set_watermark_handler, Command("set_watermark"))
        self.dp.message.register(self.remove_watermark_handler, Command("remove_watermark"))
        self.dp.message.register(self.my_watermarks_handler, Command("my_watermarks"))
        self.dp.message.register(self.collections_handler, Command("collections"))
        
        # Обработчики состояний
        self.dp.message.register(
            self.watermark_name_received_handler, 
            WatermarkStates.waiting_for_watermark_name,
            F.text
        )
        
        self.dp.message.register(
            self.watermark_collection_received_handler, 
            WatermarkStates.waiting_for_watermark_collection,
            F.text
        )
        
        self.dp.message.register(
            self.watermark_image_received_handler, 
            WatermarkStates.waiting_for_watermark_image,
            F.photo | F.document
        )

        self.dp.message.register(
            self.watermark_size_received_handler,
            WatermarkStates.waiting_for_watermark_size,
            F.text
        )
        
        self.dp.message.register(
            self.watermark_action_handler, 
            WatermarkStates.watermark_preview,
            F.text
        )

        self.dp.message.register(self.process_photo_handler, WatermarkStates.waiting_for_photo, F.photo)
        
        self.dp.message.register(
            self.watermark_selection_handler,
            WatermarkStates.waiting_for_watermark_selection,
            F.text
        )
        
        # Обработчики медиа
        self.dp.message.register(self.media_handler, F.photo)
        self.dp.message.register(self.animation_handler, F.animation)
        self.dp.message.register(self.document_handler, F.document)

    async def start_handler(self, message: Message):
        """Обработка команды /start"""
        await message.answer(
            "👋 Привет! Я бот для работы с водяными знаками.\n\n"
            "📌 Установи свою водяную знак: /set_watermark\n"
            "📋 Посмотреть мои ватермарки: /my_watermarks\n"
            "🗂️ Управление коллекциями: /collections\n"
            "🔍 Удали водяной знак с фото: /remove_watermark\n"
            "🖼️ Отправь фото или GIF для добавления водяного знака!"
        )

    async def collections_handler(self, message: Message, state: FSMContext):
        """Управление коллекциями"""
        user_id = message.from_user.id
        collections = await self.get_user_collections(user_id)
        
        keyboard = self.get_collections_management_keyboard(collections)
        await message.answer(
            "🗂️ Управление коллекциями ватермарок:\n\n"
            "• Выберите коллекцию для просмотра ватермарок\n"
            "• Или создайте новую коллекцию",
            reply_markup=keyboard
        )
        await state.set_state(WatermarkStates.managing_collections)

    def get_collections_management_keyboard(self, collections: Dict[str, List[str]]) -> InlineKeyboardMarkup:
        """Клавиатура для управления коллекциями"""
        builder = InlineKeyboardBuilder()
        
        # Кнопки для стандартных коллекций
        for collection_name in DEFAULT_COLLECTIONS:
            count = len(collections.get(collection_name, []))
            builder.button(
                text=f"{collection_name} ({count})", 
                callback_data=f"collection_view:{collection_name}"
            )
        
        # Кнопки для пользовательских коллекций (исключая стандартные)
        user_collections = [name for name in collections.keys() if name not in DEFAULT_COLLECTIONS]
        for collection_name in user_collections:
            count = len(collections.get(collection_name, []))
            builder.button(
                text=f"{collection_name} ({count}) ✏️", 
                callback_data=f"collection_view:{collection_name}"
            )
        
        builder.button(text="➕ Создать коллекцию", callback_data="create_collection")
        builder.button(text="❌ Закрыть", callback_data="close_collections")
        
        builder.adjust(2)  # По 2 кнопки в строке
        return builder.as_markup()

    def get_collection_watermarks_keyboard(self, collection_name: str, watermarks: List[str]) -> InlineKeyboardMarkup:
        """Клавиатура для ватермарок в коллекции"""
        builder = InlineKeyboardBuilder()
        
        for watermark_name in watermarks:
            builder.button(
                text=f"🔹 {watermark_name}", 
                callback_data=f"watermark_info:{collection_name}:{watermark_name}"
            )
        
        if collection_name not in DEFAULT_COLLECTIONS:
            builder.button(text="🗑️ Удалить коллекцию", callback_data=f"delete_collection:{collection_name}")
        
        builder.button(text="⬅️ Назад", callback_data="back_to_collections")
        builder.button(text="❌ Закрыть", callback_data="close_collections")
        
        builder.adjust(1)  # По 1 кнопке в строке
        return builder.as_markup()

    async def my_watermarks_handler(self, message: Message):
        """Показать список ватермарок пользователя"""
        user_id = message.from_user.id
        watermark_names = await self.get_watermark_names(user_id)
        collections = await self.get_user_collections(user_id)
        
        if not watermark_names:
            await message.answer("❌ У вас нет сохраненных ватермарок. Используйте /set_watermark чтобы добавить.")
            return
        
        text = "📋 Ваши ватермарки:\n\n"
        for name in watermark_names:
            # Находим в каких коллекциях находится ватермарка
            watermark_collections = []
            for collection_name, watermarks in collections.items():
                if name in watermarks:
                    watermark_collections.append(collection_name)
            
            collections_text = ", ".join(watermark_collections) if watermark_collections else "Без коллекции"
            
            # Получаем размер ватермарки
            metadata = await self.get_watermark_metadata(user_id, name)
            size_percent = int(metadata.get("size", 0.15) * 100)
            
            text += f"• {name} ({collections_text}) - размер: {size_percent}%\n"
        
        await message.answer(text)

    async def set_watermark_handler(self, message: Message, state: FSMContext):
        """Начало процесса установки ватермарки"""
        await state.set_state(WatermarkStates.waiting_for_watermark_name)
        await message.answer(
            "📝 Введите название для вашей ватермарки (например, название канала):",
            reply_markup=ReplyKeyboardRemove()
        )

    async def watermark_name_received_handler(self, message: Message, state: FSMContext):
        """Обработка названия ватермарки"""
        watermark_name = message.text.strip()
        
        if not watermark_name:
            await message.answer("❌ Название не может быть пустым. Попробуйте еще раз:")
            return
            
        # Сохраняем название во временные данные
        await state.update_data(watermark_name=watermark_name)
        await state.set_state(WatermarkStates.waiting_for_watermark_collection)
        
        # Показываем клавиатуру выбора коллекции
        user_id = message.from_user.id
        collections = await self.get_user_collections(user_id)
        keyboard = self.get_collection_selection_keyboard(collections)
        
        await message.answer(
            f"📁 Выберите коллекцию для ватермарки '{watermark_name}':",
            reply_markup=keyboard
        )

    def get_collection_selection_keyboard(self, collections: Dict[str, List[str]]) -> InlineKeyboardMarkup:
        """Клавиатура для выбора коллекции"""
        builder = InlineKeyboardBuilder()
        
        for collection_name in collections.keys():
            count = len(collections[collection_name])
            builder.button(
                text=f"{collection_name} ({count})", 
                callback_data=f"select_collection:{collection_name}"
            )
        
        builder.button(text="❌ Отмена", callback_data="cancel_watermark")
        builder.adjust(2)
        return builder.as_markup()

    async def watermark_collection_received_handler(self, message: Message, state: FSMContext):
        """Обработка выбора коллекции через inline кнопки"""
        # Этот метод будет обрабатывать callback'и от inline кнопок
        pass

    async def watermark_image_received_handler(self, message: Message, state: FSMContext):
        """Обработка изображения ватермарки"""
        try:
            user_id = message.from_user.id
            state_data = await state.get_data()
            watermark_name = state_data.get('watermark_name')
            collection_name = state_data.get('collection_name', 'Без коллекции')
            
            if not watermark_name:
                await message.answer("❌ Ошибка: название ватермарки не найдено. Начните заново.")
                await state.clear()
                return
            
            if message.photo:
                file_id = message.photo[-1].file_id
            elif message.document:
                file_id = message.document.file_id
            else:
                await message.answer("❌ Пожалуйста, отправь изображение!")
                return
            
            file = await self.bot.get_file(file_id)
            file_bytes = await self.bot.download_file(file.file_path)
            
            # Сохраняем оригинальное изображение и переходим к выбору размера
            await state.update_data(
                watermark_name=watermark_name,
                collection_name=collection_name,
                original_watermark=file_bytes.getvalue()
            )
            
            await state.set_state(WatermarkStates.waiting_for_watermark_size)
            await message.answer(
                "🔢 Введите размер ватермарки в процентах (от 5 до 50):\n\n"
                "Например:\n"
                "• 10 - маленький размер\n"
                "• 15 - средний размер (по умолчанию)\n"
                "• 25 - большой размер\n"
                "• 40 - очень большой размер"
            )
            
        except Exception as e:
            logger.error(f"Error in watermark_image_received_handler: {e}")
            await message.answer("❌ Произошла ошибка при обработке изображения")
            await state.clear()

    async def watermark_size_received_handler(self, message: Message, state: FSMContext):
        """Обработка размера ватермарки"""
        try:
            user_id = message.from_user.id
            text = message.text.strip()
            
            # Проверяем, что введено число
            try:
                size_percent = float(text)
            except ValueError:
                await message.answer("❌ Пожалуйста, введите число от 5 до 50:")
                return
            
            # Проверяем диапазон
            if size_percent < 5 or size_percent > 50:
                await message.answer("❌ Размер должен быть от 5 до 50 процентов. Попробуйте еще раз:")
                return
            
            # Преобразуем проценты в коэффициент (0.05 - 0.5)
            scale = size_percent / 100.0
            
            # Получаем данные из состояния
            state_data = await state.get_data()
            watermark_name = state_data.get('watermark_name')
            collection_name = state_data.get('collection_name', 'Без коллекции')
            original_watermark = state_data.get('original_watermark')
            
            if not all([watermark_name, original_watermark]):
                await message.answer("❌ Ошибка: данные ватермарки не найдены. Начните заново.")
                await state.clear()
                return
            
            # Сохраняем в user_data
            self.user_data[user_id] = {
                "watermark_name": watermark_name,
                "collection_name": collection_name,
                "original_watermark": original_watermark,
                "watermark": original_watermark,
                "watermark_size": scale,  # Сохраняем выбранный размер
                "no_bg": False,
                "inverted": False
            }
            
            # Создаем предпросмотр с выбранным размером
            preview = await self.create_watermark_preview(user_id)
            
            await message.answer_photo(
                types.BufferedInputFile(
                    preview,
                    filename="preview.png"
                ),
                caption=f"🔍 Предпросмотр ватермарки '{watermark_name}' (коллекция: {collection_name}, размер: {int(size_percent)}%)\n\nВыберите действие:",
                reply_markup=self.get_watermark_actions_keyboard()
            )
            
            await state.set_state(WatermarkStates.watermark_preview)
            
        except Exception as e:
            logger.error(f"Error in watermark_size_received_handler: {e}")
            await message.answer("❌ Произошла ошибка при установке размера")
            await state.clear()

    async def invert_watermark_colors(self, watermark_bytes: bytes) -> bytes:
        """Инвертирует цвета ватермарки (белое становится черным и наоборот)"""
        try:
            with Image.open(BytesIO(watermark_bytes)) as img:
                img = img.convert("RGBA")
                
                # Получаем данные пикселей
                pixels = img.load()
                width, height = img.size
                
                # Инвертируем каждый пиксель
                for y in range(height):
                    for x in range(width):
                        r, g, b, a = pixels[x, y]
                        # Инвертируем только RGB, сохраняем альфа-канал
                        pixels[x, y] = (255 - r, 255 - g, 255 - b, a)
                
                output = BytesIO()
                img.save(output, format="PNG")
                return output.getvalue()
                
        except Exception as e:
            logger.error(f"Error inverting watermark colors: {e}")
            return watermark_bytes
        
    async def create_watermark_preview(self, user_id: int) -> bytes:
        """Создание предпросмотра ватермарки на контрастном фоне"""
        try:
            # Создаем тестовое изображение с градиентом от темного к светлому
            width, height = 400, 300
            test_image = Image.new('RGB', (width, height), color='black')
            draw = ImageDraw.Draw(test_image)

            # Получаем текущую ватермарку и размер
            current_watermark = self.user_data[user_id]["watermark"]
            watermark_size = self.user_data[user_id].get("watermark_size", 0.15)

            if not self.user_data[user_id]["no_bg"]:
                current_watermark = await self.remove_background(current_watermark)
            
            # Рисуем градиентный фон для демонстрации видимости
            for i in range(width):
                # Градиент от темно-серого к светло-серому
                gray_value = int(50 + (i / width) * 155)
                color = (gray_value, gray_value, gray_value)
                draw.line([(i, 0), (i, height)], fill=color)
            
            test_image_bytes = BytesIO()
            test_image.save(test_image_bytes, format='PNG')
            
            # Применяем ватермарку с сохраненным размером
            return await self.apply_watermark_to_image(
                test_image_bytes.getvalue(),
                current_watermark,
                scale=watermark_size  # Используем сохраненный размер
            )
        except Exception as e:
            logger.error(f"Error creating preview: {e}")
            # Fallback - белый фон
            test_image = Image.new('RGB', (400, 300), color='white')
            test_image_bytes = BytesIO()
            test_image.save(test_image_bytes, format='PNG')
            
            # Берем текущее состояние ватермарки
            current_watermark = self.user_data[user_id]["watermark"]
            watermark_size = self.user_data[user_id].get("watermark_size", 0.15)
                
            return await self.apply_watermark_to_image(
                test_image_bytes.getvalue(),
                current_watermark,
                scale=watermark_size
            )

    def get_watermark_actions_keyboard(self, inverted: bool = False):
        """Клавиатура действий с ватермаркой с кнопкой инверсии"""
        builder = ReplyKeyboardBuilder()
        builder.button(text="✅ Сохранить")
        builder.button(text="🧹 Удалить фон")
        builder.button(text="🔄 Инвертировать" if not inverted else "🔄 Вернуть цвета")
        builder.button(text="✏️ Изменить размер")  # Новая кнопка для изменения размера
        builder.button(text="❌ Отмена")
        return builder.as_markup(resize_keyboard=True)

    def get_watermark_selection_keyboard(self, collections: Dict[str, List[str]]) -> InlineKeyboardMarkup:
        """Создает inline клавиатуру для выбора ватермарки по коллекциям"""
        builder = InlineKeyboardBuilder()
        
        for collection_name, watermarks in collections.items():
            if watermarks:  # Только коллекции с ватермарками
                builder.button(
                    text=f"📁 {collection_name} ({len(watermarks)})",
                    callback_data=f"show_collection:{collection_name}"
                )
        
        builder.button(text="❌ Отмена", callback_data="cancel_selection")
        builder.adjust(1)
        return builder.as_markup()

    def get_watermarks_in_collection_keyboard(self, collection_name: str, watermarks: List[str]) -> InlineKeyboardMarkup:
        """Клавиатура для выбора конкретной ватермарки в коллекции"""
        builder = InlineKeyboardBuilder()
        
        for watermark_name in watermarks:
            builder.button(
                text=f"🔹 {watermark_name}",
                callback_data=f"select_watermark:{collection_name}:{watermark_name}"
            )
        
        builder.button(text="⬅️ Назад к коллекциям", callback_data="back_to_collections_list")
        builder.button(text="❌ Отмена", callback_data="cancel_selection")
        builder.adjust(1)
        return builder.as_markup()

    async def watermark_action_handler(self, message: Message, state: FSMContext):
        user_id = message.from_user.id
        text = message.text
        
        if not text or user_id not in self.user_data:
            await message.answer("❌ Сессия истекла, начните заново")
            await state.clear()
            return

        try:
            if text == "✅ Сохранить":
                watermark_name = self.user_data[user_id]["watermark_name"]
                collection_name = self.user_data[user_id]["collection_name"]
                watermark = self.user_data[user_id]["watermark"]
                watermark_size = self.user_data[user_id].get("watermark_size", 0.15)
                
                await self.save_user_watermark(user_id, watermark_name, watermark, watermark_size)
                await self.add_watermark_to_collection(user_id, watermark_name, collection_name)
                
                await message.answer(
                    f"✅ Ватермарка '{watermark_name}' успешно сохранена в коллекцию '{collection_name}'!\n"
                    f"📏 Размер: {int(watermark_size * 100)}%",
                    reply_markup=ReplyKeyboardRemove()
                )
                await state.clear()
                
            elif text == "🧹 Удалить фон":
                # Используем текущую ватермарку (может быть уже инвертирована)
                current_watermark = self.user_data[user_id]["watermark"]
                watermark_no_bg = await self.remove_background(current_watermark)
                
                self.user_data[user_id]["watermark"] = watermark_no_bg
                self.user_data[user_id]["no_bg"] = True
                
                preview = await self.create_watermark_preview(user_id)
                
                await message.answer_photo(
                    types.BufferedInputFile(
                        preview,
                        filename="watermark_preview.png"
                    ), 
                    caption="🔍 Предпросмотр с удаленным фоном:",
                    reply_markup=self.get_watermark_actions_keyboard(
                        self.user_data[user_id].get("inverted", False)
                    )
                )
                
            elif text in ["🔄 Инвертировать", "🔄 Вернуть цвета"]:
                if self.user_data[user_id].get("inverted", False):
                    # Возвращаем оригинальные цвета
                    base_watermark = self.user_data[user_id]["original_watermark"]
                    
                    # Если был удален фон, применяем удаление фона к оригиналу
                    if self.user_data[user_id]["no_bg"]:
                        base_watermark = await self.remove_background(base_watermark)
                    
                    self.user_data[user_id]["watermark"] = base_watermark
                    self.user_data[user_id]["inverted"] = False
                    action_text = "возвращены"
                else:
                    # Инвертируем текущую ватермарку
                    current_watermark = self.user_data[user_id]["watermark"]
                    self.user_data[user_id]["watermark"] = await self.invert_watermark_colors(current_watermark)
                    self.user_data[user_id]["inverted"] = True
                    action_text = "инвертированы"
                
                preview = await self.create_watermark_preview(user_id)
                
                await message.answer_photo(
                    types.BufferedInputFile(
                        preview,
                        filename="watermark_preview.png"
                    ), 
                    caption=f"🔍 Предпросмотр с {action_text} цветами:",
                    reply_markup=self.get_watermark_actions_keyboard(
                        self.user_data[user_id].get("inverted", False)
                    )
                )
                
            elif text == "✏️ Изменить размер":
                # Переходим к изменению размера
                await state.set_state(WatermarkStates.waiting_for_watermark_size)
                current_size = int(self.user_data[user_id].get("watermark_size", 0.15) * 100)
                await message.answer(
                    f"🔢 Текущий размер: {current_size}%\n"
                    "Введите новый размер в процентах (от 5 до 50):",
                    reply_markup=ReplyKeyboardRemove()
                )
                
            elif text == "❌ Отмена":
                if user_id in self.user_data:
                    del self.user_data[user_id]
                await message.answer(
                    "❌ Установка ватермарки отменена",
                    reply_markup=ReplyKeyboardRemove()
                )
                await state.clear()
                
            else:
                await message.answer("Пожалуйста, используйте кнопки:", 
                                reply_markup=self.get_watermark_actions_keyboard(
                                    self.user_data[user_id].get("inverted", False)
                                ))
                
        except Exception as e:
            logger.error(f"Error in watermark_action_handler: {e}")
            await message.answer("❌ Произошла ошибка при обработке")
            await state.clear()

    async def remove_watermark_handler(self, message: Message, state: FSMContext):
        """Обработка команды удаления водяного знака"""
        await message.answer(
            "📤 Отправь мне фото с водяным знаком для удаления"
        )
        await state.set_state(WatermarkStates.waiting_for_photo)

    async def process_photo_handler(self, message: Message, state: FSMContext):
        """Обработка фото для удаления водяного знака"""
        try:
            await message.answer("🔍 Обрабатываю изображение... Это может занять несколько минут.")

            # Скачиваем фото
            file_id = message.photo[-1].file_id
            file = await self.bot.get_file(file_id)
            photo_path = f"temp/watermarked_{file.file_id}.jpg"
            await self.bot.download_file(file.file_path, photo_path)

            # Удаляем водяной знак через PxBee API
            processed_path = await self.pxbee_api.remove_watermark(photo_path)
            
            if processed_path and os.path.exists(processed_path):
                # Отправляем результат
                await message.answer_photo(
                    FSInputFile(processed_path),
                    caption="✅ Водяной знак успешно удален!"
                )
                
                # Очищаем временные файлы
                try:
                    os.remove(photo_path)
                    os.remove(processed_path)
                except:
                    pass
            else:
                await message.answer("❌ Не удалось удалить водяной знак. Попробуй ещё раз.")

        except Exception as e:
            logger.error(f"Ошибка при удалении водяного знака: {e}")
            await message.answer("❌ Произошла ошибка при обработке фото.")
        finally:
            await state.clear()

    async def media_handler(self, message: Message, state: FSMContext):
        """Обработка фото для наложения ватермарки"""
        user_id = message.from_user.id
        collections = await self.get_user_collections(user_id)
        
        # Проверяем есть ли вообще ватермарки
        has_watermarks = any(len(watermarks) > 0 for watermarks in collections.values())
        
        if not has_watermarks:
            await message.answer(
                "❌ У вас нет сохраненных ватермарок!\nИспользуйте /set_watermark для добавления"
            )
            return
        
        # Сохраняем фото во временные данные
        file_id = message.photo[-1].file_id
        file = await self.bot.get_file(file_id)
        file_bytes = await self.bot.download_file(file.file_path)
        
        await state.update_data(
            media_file_bytes=file_bytes.getvalue(),
            media_type="photo"
        )
        
        # Показываем меню выбора коллекции
        await message.answer(
            "🔍 Выберите коллекцию для наложения ватермарки:",
            reply_markup=self.get_watermark_selection_keyboard(collections)
        )
        
        await state.set_state(WatermarkStates.waiting_for_watermark_selection)

    async def handle_callback_query(self, callback_query: types.CallbackQuery, state: FSMContext):
        """Обработка inline кнопок"""
        data = callback_query.data
        user_id = callback_query.from_user.id
        
        try:
            if data.startswith("select_collection:"):
                # Выбор коллекции при создании ватермарки
                collection_name = data.split(":")[1]
                await state.update_data(collection_name=collection_name)
                await callback_query.message.edit_text(
                    f"📎 Теперь отправьте изображение для ватермарки (коллекция: {collection_name}):"
                )
                await state.set_state(WatermarkStates.waiting_for_watermark_image)
                
            elif data.startswith("show_collection:"):
                # Показать ватермарки в коллекции
                collection_name = data.split(":")[1]
                collections = await self.get_user_collections(user_id)
                watermarks = collections.get(collection_name, [])
                
                if watermarks:
                    keyboard = self.get_watermarks_in_collection_keyboard(collection_name, watermarks)
                    await callback_query.message.edit_text(
                        f"📁 Коллекция: {collection_name}\nВыберите ватермарку:",
                        reply_markup=keyboard
                    )
                else:
                    await callback_query.answer("❌ В этой коллекции нет ватермарок", show_alert=True)
                    
            elif data.startswith("select_watermark:"):
                # Выбор конкретной ватермарки
                parts = data.split(":")
                collection_name = parts[1]
                watermark_name = parts[2]
                
                # Получаем сохраненные данные медиа
                state_data = await state.get_data()
                media_file_bytes = state_data.get('media_file_bytes')
                media_type = state_data.get('media_type')
                
                if not media_file_bytes:
                    await callback_query.answer("❌ Ошибка: данные медиа не найдены")
                    return
                
                # Получаем выбранную ватермарку и ее размер
                user_watermarks = await self.get_user_watermarks(user_id)
                watermark_bytes = user_watermarks.get(watermark_name)
                watermark_metadata = await self.get_watermark_metadata(user_id, watermark_name)
                watermark_size = watermark_metadata.get("size", 0.15)
                
                if not watermark_bytes:
                    await callback_query.answer(f"❌ Ватермарка '{watermark_name}' не найдена")
                    return
                
                try:
                    # Обрабатываем медиа с выбранной ватермаркой и ее размером
                    if media_type == "photo":
                        result = await self.apply_watermark_to_image(
                            media_file_bytes, 
                            watermark_bytes,
                            scale=watermark_size  # Используем сохраненный размер
                        )
                        result_file = BufferedInputFile(
                            result,
                            filename=f"result_with_{watermark_name}.png"
                        )
                        size_percent = int(watermark_size * 100)
                        await callback_query.message.answer_photo(
                            result_file,
                            caption=f"✅ Фото обработано с ватермаркой '{watermark_name}' (коллекция: {collection_name}, размер: {size_percent}%)"
                        )
                        await callback_query.message.delete()  # Удаляем меню выбора
                    else:
                        await callback_query.message.answer("❌ Этот тип медиа пока не поддерживается")
                        
                except Exception as e:
                    logger.error(f"Ошибка обработки медиа: {e}")
                    await callback_query.message.answer("❌ Произошла ошибка при обработке файла")
                finally:
                    await state.clear()
                    
            elif data == "back_to_collections_list":
                # Назад к списку коллекций
                collections = await self.get_user_collections(user_id)
                keyboard = self.get_watermark_selection_keyboard(collections)
                await callback_query.message.edit_text(
                    "🔍 Выберите коллекцию для наложения ватермарки:",
                    reply_markup=keyboard
                )
                
            elif data.startswith("collection_view:"):
                # Просмотр коллекции в управлении
                collection_name = data.split(":")[1]
                collections = await self.get_user_collections(user_id)
                watermarks = collections.get(collection_name, [])
                
                keyboard = self.get_collection_watermarks_keyboard(collection_name, watermarks)
                await callback_query.message.edit_text(
                    f"📁 Коллекция: {collection_name}\nВатермарки ({len(watermarks)}):\n" + 
                    "\n".join([f"• {wm}" for wm in watermarks]) if watermarks else "Нет ватермарок",
                    reply_markup=keyboard
                )
                
            elif data.startswith("delete_collection:"):
                # Удаление коллекции
                collection_name = data.split(":")[1]
                if await self.delete_collection(user_id, collection_name):
                    await callback_query.answer(f"✅ Коллекция '{collection_name}' удалена")
                    collections = await self.get_user_collections(user_id)
                    keyboard = self.get_collections_management_keyboard(collections)
                    await callback_query.message.edit_text(
                        "🗂️ Управление коллекциями ватермарок:",
                        reply_markup=keyboard
                    )
                else:
                    await callback_query.answer("❌ Не удалось удалить коллекцию", show_alert=True)
                    
            elif data == "create_collection":
                # Создание новой коллекции
                await callback_query.message.answer(
                    "📝 Введите название для новой коллекции:",
                    reply_markup=ReplyKeyboardRemove()
                )
                await state.set_state(WatermarkStates.waiting_for_collection_name)
                await state.update_data(edit_message_id=callback_query.message.message_id)
                
            elif data == "back_to_collections":
                # Назад к списку коллекций в управлении
                collections = await self.get_user_collections(user_id)
                keyboard = self.get_collections_management_keyboard(collections)
                await callback_query.message.edit_text(
                    "🗂️ Управление коллекциями ватермарок:",
                    reply_markup=keyboard
                )
                
            elif data in ["cancel_watermark", "cancel_selection", "close_collections"]:
                # Отмена операций
                await callback_query.message.delete()
                await state.clear()
                
            await callback_query.answer()
            
        except Exception as e:
            logger.error(f"Error in callback handler: {e}")
            await callback_query.answer("❌ Произошла ошибка", show_alert=True)

    async def watermark_selection_handler(self, message: Message, state: FSMContext):
        """Обработка выбора ватермарки через inline кнопки"""
        # Этот метод теперь обрабатывается в handle_callback_query
        await message.answer("❌ Пожалуйста, используйте кнопки меню для выбора")

    async def animation_handler(self, message: Message, state: FSMContext):
        """Обработка GIF-анимаций"""
        user_id = message.from_user.id
        collections = await self.get_user_collections(user_id)
        
        has_watermarks = any(len(watermarks) > 0 for watermarks in collections.values())
        
        if not has_watermarks:
            await message.answer(
                "❌ У вас нет сохраненных ватермарок!\nИспользуйте /set_watermark для добавления"
            )
            return
        
        # Сохраняем GIF во временные данные
        file_id = message.animation.file_id
        file = await self.bot.get_file(file_id)
        file_bytes = await self.bot.download_file(file.file_path)
        
        await state.update_data(
            media_file_bytes=file_bytes.getvalue(),
            media_type="gif"
        )
        
        # Показываем меню выбора ватермарки
        await message.answer(
            "🔍 Выберите коллекцию для наложения ватермарки:",
            reply_markup=self.get_watermark_selection_keyboard(collections)
        )
        
        await state.set_state(WatermarkStates.waiting_for_watermark_selection)

    async def document_handler(self, message: Message, state: FSMContext):
        """Обработка документов"""
        mime_type = message.document.mime_type
        
        if mime_type == "image/gif":
            await self.animation_handler(message, state)
        elif mime_type in ["video/mp4", "video/quicktime"]:
            await message.answer("❌ Обработка видео временно недоступна")
        else:
            await message.answer("❌ Пожалуйста, отправьте фото или GIF")

    async def apply_watermark_to_video(self, video_bytes: bytes, watermark_bytes: bytes) -> bytes:
        """Упрощенная обработка видео (заглушка)"""
        # В реальной реализации здесь должна быть обработка видео
        return video_bytes

    async def apply_watermark_to_gif(self, gif_bytes: bytes, watermark_bytes: bytes) -> bytes:
        """Упрощенная обработка GIF (заглушка)"""
        # В реальной реализации здесь должна быть обработка GIF
        return gif_bytes

    async def run(self):
        """Запуск бота"""
        # Добавляем обработчик callback запросов
        self.dp.callback_query.register(self.handle_callback_query)

        await self.dp.start_polling(self.bot)

if __name__ == "__main__":
    token = os.getenv("API_TOKEN")
    if not token:
        raise ValueError("API_TOKEN not found in environment variables")
    
    bot = WatermarkBot(token)

    if os.name == 'nt':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

    asyncio.run(bot.run())