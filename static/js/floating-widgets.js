document.addEventListener('DOMContentLoaded', function () {
    const enquiryForm = document.getElementById('floatingEnquiryForm');
    if (!enquiryForm) return;

    const alertBox = document.getElementById('floatingEnquiryAlert');
    const submitBtn = document.getElementById('floatingEnquirySubmitBtn');
    const defaultBtnText = submitBtn ? submitBtn.innerHTML : 'Submit Enquiry';

    function clearErrors() {
        if (alertBox) {
            alertBox.className = 'alert d-none';
            alertBox.textContent = '';
        }
        enquiryForm.querySelectorAll('.is-invalid').forEach(function (el) {
            el.classList.remove('is-invalid');
        });
        enquiryForm.querySelectorAll('.enquiry-field-error').forEach(function (el) {
            el.textContent = '';
            el.classList.add('d-none');
        });
    }

    function showAlert(type, message) {
        if (!alertBox) return;
        alertBox.className = 'alert alert-' + type;
        alertBox.textContent = message;
    }

    enquiryForm.addEventListener('submit', async function (event) {
        event.preventDefault();
        clearErrors();

        if (submitBtn) {
            submitBtn.disabled = true;
            submitBtn.innerHTML = '<span class="spinner-border spinner-border-sm me-2" role="status" aria-hidden="true"></span>Sending...';
        }

        try {
            const response = await fetch(enquiryForm.action, {
                method: 'POST',
                body: new FormData(enquiryForm),
                headers: {
                    'X-Requested-With': 'XMLHttpRequest',
                    'Accept': 'application/json',
                },
            });

            const data = await response.json();

            if (response.ok && data.success) {
                showAlert('success', data.message || 'Your enquiry has been submitted successfully.');
                enquiryForm.reset();
            } else if (data && data.errors) {
                Object.keys(data.errors).forEach(function (fieldName) {
                    const input = enquiryForm.querySelector('[name="' + fieldName + '"]');
                    const errorEl = enquiryForm.querySelector('[data-enquiry-error="' + fieldName + '"]');
                    if (input) {
                        input.classList.add('is-invalid');
                    }
                    if (errorEl) {
                        errorEl.textContent = data.errors[fieldName].join(' ');
                        errorEl.classList.remove('d-none');
                    }
                });
                showAlert('danger', 'Please fix the highlighted fields and try again.');
            } else {
                showAlert('danger', 'Unable to submit your enquiry right now. Please try again.');
            }
        } catch (err) {
            showAlert('danger', 'A network error occurred. Please check your connection and try again.');
        } finally {
            if (submitBtn) {
                submitBtn.disabled = false;
                submitBtn.innerHTML = defaultBtnText;
            }
        }
    });
});
