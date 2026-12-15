"""Detect urgent messages before any LLM or database-backed chatbot tool is called."""

EMERGENCY_PHRASES = ("ช่วยด้วย", "ติดอยู่", "ติดค้าง", "น้ำท่วมถึงคอ", "ออกจากบ้านไม่ได้")


def detect_emergency(message: str) -> bool:
    """Return whether a message contains one of the configured urgent Thai phrases."""
    normalized = message.casefold()
    return any(phrase in normalized for phrase in EMERGENCY_PHRASES)


def emergency_response(message: str, numbers: tuple[str, ...]) -> str | None:
    """Give configured emergency contacts immediately, without passing the text to an LLM."""
    if not detect_emergency(message):
        return None
    if not numbers:
        return (
            "หากกำลังตกอยู่ในอันตราย โปรดติดต่อหน่วยงานฉุกเฉินในพื้นที่ทันที "
            "และปฏิบัติตามประกาศทางการ"
        )
    contacts = " หรือ ".join(numbers)
    return (
        f"หากกำลังติดอยู่หรือมีน้ำท่วมถึงคอ โปรดโทรแจ้งเหตุฉุกเฉินทันทีที่ {contacts} "
        "หากทำได้อย่างปลอดภัย โปรดแจ้งตำแหน่งแก่เจ้าหน้าที่ และปฏิบัติตามประกาศทางการ"
    )
