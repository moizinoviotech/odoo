from odoo import SUPERUSER_ID, api, fields, models


class XHelpdeskTicket(models.Model):
    _name = "x.helpdesk.ticket"
    _description = "Helpdesk Ticket"
    _inherit = ["mail.thread"]

    name = fields.Char("Subject", required=True)
    partner_id = fields.Many2one("res.partner", "Customer")
    team_id = fields.Many2one("x.helpdesk.team", "Team")
    user_id = fields.Many2one("res.users", "Assigned to")
    priority = fields.Selection([("0", "Low"), ("1", "Medium"), ("2", "High"), ("3", "Urgent")], default="1")
    stage_id = fields.Many2one("x.helpdesk.stage", "Stage", default=lambda self: self.env.ref("x_enterprise_apps.stage_new", raise_if_not_found=False))
    tag_ids = fields.Many2many("x.helpdesk.tag", string="Tags")
    description = fields.Html("Description")


class XHelpdeskTeam(models.Model):
    _name = "x.helpdesk.team"
    _description = "Helpdesk Team"

    name = fields.Char(required=True)
    member_ids = fields.Many2many("res.users", string="Members")


class XHelpdeskStage(models.Model):
    _name = "x.helpdesk.stage"
    _description = "Helpdesk Stage"

    name = fields.Char(required=True)
    sequence = fields.Integer(default=10)


class XHelpdeskTag(models.Model):
    _name = "x.helpdesk.tag"
    _description = "Helpdesk Tag"

    name = fields.Char(required=True)


class XKnowledgeArticle(models.Model):
    _name = "x.knowledge.article"
    _description = "Knowledge Article"

    name = fields.Char("Title", required=True)
    category_id = fields.Many2one("x.knowledge.category", "Category")
    body = fields.Html("Content")
    user_id = fields.Many2one("res.users", "Author", default=lambda self: self.env.user)


class XKnowledgeCategory(models.Model):
    _name = "x.knowledge.category"
    _description = "Knowledge Category"

    name = fields.Char(required=True)


class XDocumentFile(models.Model):
    _name = "x.document.file"
    _description = "Document"

    name = fields.Char("Name", required=True)
    attachment_id = fields.Many2one("ir.attachment", "File")
    folder_id = fields.Many2one("x.document.folder", "Folder")
    partner_id = fields.Many2one("res.partner", "Owner")
    description = fields.Text()


class XDocumentFolder(models.Model):
    _name = "x.document.folder"
    _description = "Document Folder"

    name = fields.Char(required=True)


class XPlanningShift(models.Model):
    _name = "x.planning.shift"
    _description = "Planning Shift"

    name = fields.Char("Shift", required=True)
    employee_id = fields.Many2one("res.users", "Employee")
    role_id = fields.Many2one("x.planning.role", "Role")
    start_datetime = fields.Datetime("Start")
    end_datetime = fields.Datetime("End")
    state = fields.Selection([("draft", "Draft"), ("confirmed", "Confirmed"), ("done", "Done")], default="draft")


class XPlanningRole(models.Model):
    _name = "x.planning.role"
    _description = "Planning Role"

    name = fields.Char(required=True)


class XApprovalRequest(models.Model):
    _name = "x.approval.request"
    _description = "Approval Request"
    _inherit = ["mail.thread"]

    name = fields.Char("Title", required=True)
    category_id = fields.Many2one("x.approval.category", "Category")
    requester_id = fields.Many2one("res.users", "Requester", default=lambda self: self.env.user)
    approver_id = fields.Many2one("res.users", "Approver")
    amount = fields.Float("Amount")
    description = fields.Text()
    state = fields.Selection([
        ("draft", "Draft"), ("submitted", "To Approve"),
        ("approved", "Approved"), ("refused", "Refused"),
    ], default="draft")

    def action_submit(self):
        self.write({"state": "submitted"})

    def action_approve(self):
        self.write({"state": "approved"})

    def action_refuse(self):
        self.write({"state": "refused"})


class XApprovalCategory(models.Model):
    _name = "x.approval.category"
    _description = "Approval Category"

    name = fields.Char(required=True)


class XSignRequest(models.Model):
    _name = "x.sign.request"
    _description = "Sign Request"

    name = fields.Char("Document", required=True)
    partner_id = fields.Many2one("res.partner", "Signer")
    user_id = fields.Many2one("res.users", "Responsible")
    validity_date = fields.Date("Valid Until")
    state = fields.Selection([
        ("draft", "Draft"), ("sent", "Sent"),
        ("signed", "Signed"), ("refused", "Refused"),
    ], default="draft")

    def action_send(self):
        self.write({"state": "sent"})

    def action_sign(self):
        self.write({"state": "signed"})


class XSubscription(models.Model):
    _name = "x.subscription"
    _description = "Subscription"

    name = fields.Char("Reference", required=True)
    partner_id = fields.Many2one("res.partner", "Customer")
    product_name = fields.Char("Plan")
    recurring_price = fields.Float("Recurring Price")
    recurring_interval = fields.Selection([("month", "Monthly"), ("year", "Yearly")], default="month")
    date_start = fields.Date("Start Date")
    date_end = fields.Date("End Date")
    state = fields.Selection([
        ("draft", "Draft"), ("running", "In Progress"),
        ("paused", "Paused"), ("closed", "Closed"),
    ], default="draft")

    def action_start(self):
        self.write({"state": "running"})

    def action_pause(self):
        self.write({"state": "paused"})

    def action_close(self):
        self.write({"state": "closed"})


class XRentalOrder(models.Model):
    _name = "x.rental.order"
    _description = "Rental Order"

    name = fields.Char("Reference", required=True)
    partner_id = fields.Many2one("res.partner", "Customer")
    product_name = fields.Char("Rental Item")
    pickup_date = fields.Datetime("Pickup")
    return_date = fields.Datetime("Return")
    price = fields.Float("Price")
    state = fields.Selection([
        ("draft", "Draft"), ("booked", "Booked"),
        ("picked", "Picked Up"), ("returned", "Returned"),
    ], default="draft")


class XFieldServiceTask(models.Model):
    _name = "x.field.service.task"
    _description = "Field Service Task"

    name = fields.Char("Task", required=True)
    partner_id = fields.Many2one("res.partner", "Customer")
    user_id = fields.Many2one("res.users", "Technician")
    scheduled_date = fields.Datetime("Scheduled")
    address = fields.Char("Address")
    description = fields.Text()
    state = fields.Selection([
        ("new", "New"), ("scheduled", "Scheduled"),
        ("done", "Done"), ("cancelled", "Cancelled"),
    ], default="new")


class XAppointmentType(models.Model):
    _name = "x.appointment.type"
    _description = "Appointment Type"

    name = fields.Char("Appointment", required=True)
    duration = fields.Float("Duration (hours)", default=1.0)
    user_id = fields.Many2one("res.users", "Host")
    booking_ids = fields.One2many("x.appointment.booking", "type_id", "Bookings")


class XAppointmentBooking(models.Model):
    _name = "x.appointment.booking"
    _description = "Appointment Booking"

    name = fields.Char("Reference", required=True)
    type_id = fields.Many2one("x.appointment.type", "Appointment")
    partner_id = fields.Many2one("res.partner", "Customer")
    start_datetime = fields.Datetime("Start")
    state = fields.Selection([("booked", "Booked"), ("done", "Done"), ("cancelled", "Cancelled")], default="booked")


class XQualityCheck(models.Model):
    _name = "x.quality.check"
    _description = "Quality Check"

    name = fields.Char("Control Point", required=True)
    product_name = fields.Char("Product")
    control_type = fields.Selection([("pass", "Pass/Fail"), ("measure", "Measure")], default="pass")
    measure_value = fields.Float("Measured Value")
    user_id = fields.Many2one("res.users", "Responsible")
    state = fields.Selection([("draft", "Draft"), ("passed", "Passed"), ("failed", "Failed")], default="draft")

    def action_pass(self):
        self.write({"state": "passed"})

    def action_fail(self):
        self.write({"state": "failed"})


class XSocialPost(models.Model):
    _name = "x.social.post"
    _description = "Social Post"

    name = fields.Char("Campaign", required=True)
    message = fields.Text("Message")
    channel = fields.Selection([("facebook", "Facebook"), ("twitter", "X (Twitter)"), ("linkedin", "LinkedIn"), ("instagram", "Instagram")], default="facebook")
    scheduled_date = fields.Datetime("Scheduled For")
    user_id = fields.Many2one("res.users", "Author", default=lambda self: self.env.user)
    state = fields.Selection([("draft", "Draft"), ("scheduled", "Scheduled"), ("posted", "Posted")], default="draft")

    def action_post(self):
        self.write({"state": "posted"})


class XAppraisal(models.Model):
    _name = "x.appraisal"
    _description = "Employee Appraisal"

    name = fields.Char("Reference", required=True)
    employee_name = fields.Char("Employee")
    manager_id = fields.Many2one("res.users", "Manager")
    date_end = fields.Date("Deadline")
    rating = fields.Selection([("0", "No Rating"), ("1", "Needs Improvement"), ("3", "Meets Expectations"), ("5", "Exceeds Expectations")], default="0")
    state = fields.Selection([("draft", "Draft"), ("done", "Completed")], default="draft")


class XPayslip(models.Model):
    _name = "x.payslip"
    _description = "Payslip"

    name = fields.Char("Reference", required=True)
    employee_name = fields.Char("Employee")
    date_from = fields.Date("From")
    date_to = fields.Date("To")
    basic = fields.Float("Basic Salary")
    bonus = fields.Float("Bonus")
    deductions = fields.Float("Deductions")
    net = fields.Float("Net Salary", compute="_compute_net")

    def _compute_net(self):
        for r in self:
            r.net = r.basic + r.bonus - r.deductions


class XAccountingReport(models.Model):
    _name = "x.accounting.report"
    _description = "Financial Report"

    name = fields.Char("Report", required=True)
    date_from = fields.Date("From")
    date_to = fields.Date("To")
    report_type = fields.Selection([
        ("pl", "Profit & Loss"), ("balance", "Balance Sheet"),
        ("tax", "Tax Report"), ("aged", "Aged Receivables"),
    ], default="pl")
    total = fields.Float("Total")


class XEquityEsgReport(models.Model):
    _name = "x.equity.esg.report"
    _description = "Equity / ESG Report"

    name = fields.Char("Report", required=True)
    year = fields.Integer("Year")
    report_type = fields.Selection([("equity", "Equity / Cap Table"), ("esg", "ESG Report")], default="esg")
    score = fields.Float("Score")
    notes = fields.Text()


class XStudioModelViewer(models.Model):
    _name = "x.studio.customization"
    _description = "Studio Customization"

    name = fields.Char("Model Label", required=True)
    technical_name = fields.Char("Model (x_.)")
    field_ids = fields.One2many("x.studio.field", "customization_id", "Fields")


class XStudioField(models.Model):
    _name = "x.studio.field"
    _description = "Studio Field"

    name = fields.Char("Field Label", required=True)
    technical_name = fields.Char("Field (x_.)")
    ttype = fields.Selection([
        ("char", "Text"), ("integer", "Number"), ("float", "Decimal"),
        ("boolean", "Yes/No"), ("date", "Date"), ("selection", "Selection"),
    ], default="char")
    customization_id = fields.Many2one("x.studio.customization", "Model")
