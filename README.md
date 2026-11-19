# UART Listener V2

UART-моніторинг і прошивка STM32 (Windows / Linux).

## Завантажити готові збірки

| Система | Файл | Посилання |
|--------|------|-----------|
| **Windows** | `UartListener_V2_Windows.exe` | [Скачати для Windows](https://github.com/Neon20000/Uart_listener/raw/main/downloads/UartListener_V2_Windows.exe) |
| **Linux** | `UartListener_V2_Linux` | [Скачати для Linux](https://github.com/Neon20000/Uart_listener/raw/main/downloads/UartListener_V2_Linux) |

Папка з файлами: [`downloads/`](./downloads/)

### Windows
1. Скачай `UartListener_V2_Windows.exe`
2. Запусти подвійним кліком

### Linux
```bash
chmod +x UartListener_V2_Linux
./UartListener_V2_Linux
```

> Linux-збірка орієнтована на Ubuntu 22.04+ (і сумісні дистрибутиви).  
> Для прошивки STM32 потрібен встановлений **STM32CubeProgrammer**, а `STM32_Programmer_CLI` — у `PATH`.

## Можливості
- UART listen / send
- Авто-відповідь на тригер
- Прошивка STM32 через STM32CubeProgrammer CLI
- Erase / Reflash (RDP=0 → erase → flash)
- Збереження шляху до прошивки
- Compact UI для екранів 800×600

## Запуск з коду
```bash
pip install pyserial
python UartListener_V2.py
```

На Linux також потрібен пакет `python3-tk`.
