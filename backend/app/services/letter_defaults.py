"""The letters the HR department issues, as editable templates.

A template is plain text with ``{{placeholders}}``. These are filled from the employee and the company:

    {{company}} {{today}} {{ref_no}} {{name}} {{father_name}} {{code}} {{cnic}} {{designation}} {{department}}
    {{station}} {{joining_date}} {{manager}} {{gross_salary}} {{signatory}}

and from the extra inputs a template declares in ``fields`` (an input "Effective Date" is written ``{{effective_date}}``).
HR can change every text in Letters > Letter Templates; this list only seeds an empty catalog.
"""

from __future__ import annotations

SIGN_OFF = """Yours sincerely,



{{signatory}}
{{company}}"""

DEFAULTS: list[dict] = [
    {
        "name": "Offer Letter", "category": "Hiring", "requestable": False, "fields": ["Offered Designation", "Offered Gross Salary", "Joining Date", "Reply By"],
        "subject": "Offer of employment - {{offered_designation}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}},

We are pleased to offer you the position of {{offered_designation}} at {{company}}, based at {{station}}.

Your monthly gross salary will be PKR {{offered_gross_salary}}, subject to deductions and taxes as per law. You will be on probation for the first three (3) months, after which your employment will be reviewed for confirmation.

Your expected joining date is {{joining_date}}. Please confirm your acceptance by replying to this email by {{reply_by}}, and bring your CNIC, previous experience letters, educational documents and photographs on the day you join.

This offer is subject to satisfactory employment verification.

We look forward to welcoming you to the team.

""" + SIGN_OFF,
    },
    {
        "name": "Appointment Letter", "category": "Hiring", "requestable": False, "fields": ["Joining Date", "Probation (months)", "Gross Salary"],
        "subject": "Appointment as {{designation}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}},

With reference to your acceptance of our offer, we are pleased to appoint you as {{designation}} in the {{department}} department at {{station}}, effective {{joining_date}}.

Your monthly gross salary is PKR {{gross_salary}}. You will be on probation for {{probation_months}} month(s); on its successful completion you will be confirmed in writing. During probation either party may end the employment with the notice stated in the company policy.

You are required to follow the company's policies, code of conduct and confidentiality obligations, and to report to {{manager}}.

Please sign and return a copy of this letter as your acceptance.

""" + SIGN_OFF,
    },
    {
        "name": "Letter of Employment", "category": "Employment", "requestable": True, "fields": ["Addressed To", "Purpose"],
        "subject": "Letter of employment - {{name}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

To: {{addressed_to}}

TO WHOM IT MAY CONCERN

This is to certify that {{name}}, son/daughter of {{father_name}}, holding CNIC {{cnic}}, is employed with {{company}} as {{designation}} in the {{department}} department since {{joining_date}} and is currently in service.

This letter is issued on the employee's request for {{purpose}}, without any liability on the company.

""" + SIGN_OFF,
    },
    {
        "name": "Non-Disclosure Agreement", "category": "Employment", "requestable": False, "fields": [],
        "subject": "Non-disclosure and confidentiality agreement",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

NON-DISCLOSURE AGREEMENT

This agreement is made between {{company}} ("the Company") and {{name}} (CNIC {{cnic}}), {{designation}} ("the Employee").

1. The Employee will keep confidential all business, technical, financial, client and employee information learned during employment, and will not disclose or use it except for the Company's work.
2. This duty continues after the employment ends, for as long as the information is not public.
3. On leaving, the Employee will return all Company property, documents and data and keep no copies.
4. Breach of this agreement may lead to disciplinary and legal action.

Signed for the Company: {{signatory}}

Employee signature: ______________________        Date: ______________
""",
    },
    {
        "name": "Warning Letter", "category": "Discipline", "requestable": False, "fields": ["Warning Level", "Incident Date", "Details", "Expected Improvement"],
        "subject": "{{warning_level}} warning",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}} ({{code}}),

This is a {{warning_level}} warning regarding the following matter on {{incident_date}}:

{{details}}

This conduct is against company policy. We expect the following improvement: {{expected_improvement}}

Further incidents may lead to stronger disciplinary action, up to termination of employment. Please acknowledge receipt by signing the copy of this letter.

""" + SIGN_OFF + """

Employee acknowledgement: ______________________        Date: ______________
""",
    },
    {
        "name": "Show Cause Notice", "category": "Discipline", "requestable": False, "fields": ["Incident Date", "Incident", "Reply Within (days)"],
        "subject": "Show cause notice",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}} ({{code}}),

It has been reported that on {{incident_date}}: {{incident}}

You are required to explain in writing, within {{reply_within_days}} day(s) of receiving this notice, why disciplinary action should not be taken against you. If no reply is received in that time, the Company will proceed on the facts available.

""" + SIGN_OFF,
    },
    {
        "name": "Confirmation Letter", "category": "Employment", "requestable": False, "fields": ["Confirmation Date"],
        "subject": "Confirmation of employment",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}},

We are pleased to inform you that, on the basis of your performance and deliverables during probation, your employment as {{designation}} in the {{department}} department is confirmed with effect from {{confirmation_date}}.

All other terms and conditions of your appointment remain unchanged. Congratulations, and we wish you continued success with {{company}}.

""" + SIGN_OFF,
    },
    {
        "name": "Bank Letter", "category": "Employment", "requestable": True, "fields": ["Bank Name", "Addressed To", "Purpose"],
        "subject": "Bank letter - {{name}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

To: {{addressed_to}}
{{bank_name}}

Subject: Employment and salary confirmation of {{name}}

This is to confirm that {{name}}, CNIC {{cnic}}, has been working with {{company}} as {{designation}} since {{joining_date}}. The employee's monthly gross salary is PKR {{gross_salary}}.

This letter is issued at the employee's request for {{purpose}}, without any financial liability on the company.

""" + SIGN_OFF,
    },
    {
        "name": "Salary Certificate", "category": "Employment", "requestable": True, "fields": ["Addressed To"],
        "subject": "Salary certificate - {{name}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

To: {{addressed_to}}

SALARY CERTIFICATE

This is to certify that {{name}}, CNIC {{cnic}}, is employed with {{company}} as {{designation}} (employee code {{code}}) since {{joining_date}}, and receives a monthly gross salary of PKR {{gross_salary}}.

This certificate is issued on request and carries no liability for the company.

""" + SIGN_OFF,
    },
    {
        "name": "Visa Letter", "category": "Employment", "requestable": True, "fields": ["Country", "Embassy", "Purpose", "Travel From", "Travel To"],
        "subject": "Visa support letter - {{name}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

To: The Visa Officer, {{embassy}}

Subject: Visa application of {{name}}

We confirm that {{name}}, CNIC {{cnic}}, has been employed with {{company}} as {{designation}} since {{joining_date}} on a monthly gross salary of PKR {{gross_salary}}.

The employee plans to travel to {{country}} from {{travel_from}} to {{travel_to}} for {{purpose}}. The employee's leave for this period has been approved, and the employee is expected to resume duty on return.

We kindly request you to consider the application favourably.

""" + SIGN_OFF,
    },
    {
        "name": "Increment Letter", "category": "Compensation", "requestable": False, "fields": ["Effective Date", "Increment Amount", "New Gross Salary"],
        "subject": "Salary increment",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}},

In recognition of your performance, your salary is increased by PKR {{increment_amount}} with effect from {{effective_date}}. Your new monthly gross salary is PKR {{new_gross_salary}}.

All other terms of your employment remain unchanged. Please keep this information confidential.

""" + SIGN_OFF,
    },
    {
        "name": "Promotion Letter", "category": "Compensation", "requestable": False, "fields": ["Effective Date", "New Designation", "New Gross Salary"],
        "subject": "Promotion to {{new_designation}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}},

We are pleased to promote you from {{designation}} to {{new_designation}} with effect from {{effective_date}}. Your monthly gross salary becomes PKR {{new_gross_salary}}.

You will continue to report to {{manager}} unless informed otherwise. Congratulations on this well-deserved step.

""" + SIGN_OFF,
    },
    {
        "name": "Transfer Letter", "category": "Employment", "requestable": False, "fields": ["Effective Date", "New Station", "New Department"],
        "subject": "Transfer to {{new_station}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}},

Under the company's business needs you are transferred from {{station}} ({{department}}) to {{new_station}} ({{new_department}}) with effect from {{effective_date}}. Your designation and salary stay the same.

Please hand over your current responsibilities to {{manager}} before the effective date.

""" + SIGN_OFF,
    },
    {
        "name": "Termination Letter", "category": "Separation", "requestable": False, "fields": ["Effective Date", "Reason"],
        "subject": "Termination of employment",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

Dear {{name}} ({{code}}),

We regret to inform you that your employment as {{designation}} with {{company}} is terminated with effect from {{effective_date}}.

Reason: {{reason}}

Please return all company property and complete the clearance process with HR before leaving. Your final settlement will be calculated as per company policy.

""" + SIGN_OFF,
    },
    {
        "name": "Experience Letter", "category": "Separation", "requestable": False, "fields": ["Last Working Day"],
        "subject": "Experience letter - {{name}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

TO WHOM IT MAY CONCERN

This is to certify that {{name}}, son/daughter of {{father_name}}, CNIC {{cnic}}, worked with {{company}} as {{designation}} in the {{department}} department from {{joining_date}} to {{last_working_day}}.

During this period the employee's conduct and work were found satisfactory. We wish {{name}} every success in the future.

""" + SIGN_OFF,
    },
    {
        "name": "No Objection Certificate", "category": "Employment", "requestable": False, "fields": ["Purpose", "Addressed To"],
        "subject": "No objection certificate - {{name}}",
        "body": """{{company}}
Date: {{today}}
Ref: {{ref_no}}

To: {{addressed_to}}

NO OBJECTION CERTIFICATE

{{company}} has no objection to {{name}}, CNIC {{cnic}}, {{designation}}, {{purpose}}.

This certificate is issued on the employee's request and does not release the employee from any obligation towards the company.

""" + SIGN_OFF,
    },
]

KIND_NAMES = [item["name"] for item in DEFAULTS]
