Feature: The versions everything is tested with
  The numbers are in bench/.env, and nowhere else.

  Scenario: Home Assistant is the expected version
    Then Home Assistant runs the version of the bench

  Scenario: Frigate is the expected version
    Then Frigate runs the version of the bench
