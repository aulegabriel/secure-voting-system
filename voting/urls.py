from django.urls import include, path

from . import views_auth, views_panel, views_voter

voter_patterns = ([
    path("", views_voter.dashboard, name="dashboard"),
    path("election/<int:election_id>/ballot/", views_voter.ballot, name="ballot"),
    path("election/<int:election_id>/review/", views_voter.review, name="review"),
    path("election/<int:election_id>/submit/", views_voter.submit, name="submit"),
    path("election/<int:election_id>/done/", views_voter.confirmation, name="confirmation"),
], "voter")

panel_patterns = ([
    path("", views_panel.dashboard, name="dashboard"),
    path("elections/new/", views_panel.election_create, name="election_create"),
    path("elections/<int:pk>/", views_panel.election_detail, name="election_detail"),
    path("elections/<int:pk>/edit/", views_panel.election_edit, name="election_edit"),
    path("elections/<int:pk>/status/", views_panel.election_status, name="election_status"),
    path("elections/<int:pk>/delete/", views_panel.election_delete, name="election_delete"),
    path("elections/<int:pk>/turnout.csv", views_panel.turnout_csv, name="turnout_csv"),
    path("elections/<int:pk>/results.csv", views_panel.results_csv, name="results_csv"),
    path("elections/<int:election_pk>/positions/new/", views_panel.position_form, name="position_create"),
    path("elections/<int:election_pk>/positions/<int:pk>/edit/", views_panel.position_form, name="position_edit"),
    path("elections/<int:election_pk>/positions/<int:pk>/delete/", views_panel.position_delete, name="position_delete"),
    path("elections/<int:election_pk>/candidates/new/", views_panel.candidate_form, name="candidate_create"),
    path("elections/<int:election_pk>/candidates/<int:pk>/edit/", views_panel.candidate_form, name="candidate_edit"),
    path("elections/<int:election_pk>/candidates/<int:pk>/delete/", views_panel.candidate_delete, name="candidate_delete"),
    path("voters/", views_panel.voter_list, name="voters"),
    path("voters/new/", views_panel.voter_form, name="voter_create"),
    path("voters/import/", views_panel.voter_import, name="voter_import"),
    path("voters/<int:pk>/edit/", views_panel.voter_form, name="voter_edit"),
    path("voters/<int:pk>/toggle/", views_panel.voter_toggle, name="voter_toggle"),
], "panel")

urlpatterns = [
    path("", views_auth.login_view, name="login"),
    path("login/", views_auth.login_view),
    path("verify/", views_auth.verify_otp_view, name="verify_otp"),
    path("verify/resend/", views_auth.resend_otp_view, name="resend_otp"),
    path("logout/", views_auth.logout_view, name="logout"),
    path("vote/", include(voter_patterns)),
    path("panel/", include(panel_patterns)),
    path("results/<int:election_id>/", views_voter.results, name="results"),
    path("results/<int:election_id>/data/", views_voter.results_data, name="results_data"),
]
