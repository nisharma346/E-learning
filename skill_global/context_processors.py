from .models import ContactInformation


def contact_information(request):
    return {'contact_information': ContactInformation.get_solo()}
