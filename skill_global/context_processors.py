from .models import ContactInformation


def format_phone_href(phone_number):
    """Return a clean tel: value keeping a leading '+' and digits."""
    if not phone_number:
        return ''
    cleaned = ''.join(ch for ch in phone_number if ch.isdigit())
    if not cleaned:
        return ''
    return f'+{cleaned}' if phone_number.strip().startswith('+') else cleaned


def digits_only(phone_number):
    """Return digits only for WhatsApp wa.me links."""
    if not phone_number:
        return ''
    return ''.join(ch for ch in phone_number if ch.isdigit())


def contact_information(request):
    info = ContactInformation.get_solo()
    whatsapp_source = info.whatsapp_number or info.phone_number
    return {
        'contact_information': info,
        'floating_phone_href': format_phone_href(info.phone_number),
        'floating_whatsapp_digits': digits_only(whatsapp_source),
    }
