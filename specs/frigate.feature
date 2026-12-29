Feature: Frigate, for those who use it

  Background:
    Given Easy Cameras is installed
    And Frigate is connected to Home Assistant
    And the Cameras page is in my menu

  Scenario: Add a camera
    When I add the camera "Front door"
    Then Frigate looks for people in the small picture of "Front door"
    And Home Assistant shows "Front door" only once
    And its live video plays

  Scenario: Frigate already has it
    Given Frigate already has my camera
    When I add the camera "Front door"
    Then Frigate has my camera only once
    And "Front door" is on the Cameras page

  Scenario: Another camera has the same name
    Given Frigate already has another camera called "Front door"
    When I add the camera "Front door"
    Then Frigate has both

  Scenario: Frigate does not answer
    Given Frigate does not answer
    When I add the camera "Front door"
    Then I am told that Frigate did not take it
    When I go on without Frigate
    Then "Front door" is on the Cameras page

  Scenario: Frigate asks for an account
    Given Frigate asks for an account
    When I add the camera "Front door"
    Then I am asked for Frigate's account
    And I am told that its certificate is not trusted
    When I type it, and switch off the check of the certificate
    Then Frigate looks for people in the small picture of "Front door"

  Scenario: Go on without Frigate's account
    Given Frigate asks for an account
    When I add the camera "Front door"
    Then I am asked for Frigate's account
    When I go on without Frigate
    Then "Front door" is on the Cameras page

  Scenario: A wrong account for Frigate
    Given Frigate asks for an account
    When I add the camera "Front door"
    And I type a wrong one, and switch off the check of the certificate
    Then I am told that Frigate refused the account

  Scenario: Frigate behind another sign-in
    Given Frigate is behind another sign-in
    When I add the camera "Front door"
    Then I am told that Easy Cameras cannot pass that sign-in
    When I go on without Frigate
    Then "Front door" is on the Cameras page

  Scenario: Remove a camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then Frigate no longer has it

  Scenario: Remove one camera of two
    When I add the camera "Front door"
    And I add the camera "Garden"
    And I remove "Front door"
    Then Frigate still looks for people on "Garden"
    And Home Assistant still knows what "Garden" sees

  Scenario: Add a camera back without Easy Cameras
    When I add the camera "Front door"
    And I remove "Front door"
    And I add it to Home Assistant without Easy Cameras
    Then Home Assistant shows my camera

  Scenario: Remove one that Frigate already had
    Given Frigate already has my camera
    When I add the camera "Front door"
    And I remove "Front door"
    Then Frigate has my camera only once

  Scenario: Remove a camera while Frigate does not answer
    When I add the camera "Front door"
    And Frigate does not answer
    And I remove "Front door"
    Then I am told that Frigate still has it

  Scenario: Remove a camera while Frigate asks for an account
    When I add the camera "Front door"
    And Frigate starts to ask for an account
    And I remove "Front door"
    Then I am told that Frigate still has it, and that it asked for an account

  Scenario: Uninstall Easy Cameras
    When I add the camera "Front door"
    And I uninstall Easy Cameras
    Then Home Assistant shows its own picture of "Front door" again, beside Frigate's

  Scenario: A camera that does not answer every question
    When I add a camera that does not answer every question
    Then Frigate looks for people in the large picture of "Front door"

  Scenario: What I set in Frigate myself stays
    Given Frigate has settings of my own
    When I add the camera "Front door"
    And I switch its recording off, in its view
    Then Frigate still has my settings

  Scenario: Frigate keeps the people it sees
    When I add the camera "Front door"
    Then Frigate records "Front door" when it sees a person, and keeps a photo

  Scenario: A person was seen
    When I add the camera "Front door"
    And Frigate sees a person in front of it
    Then the Cameras page shows how long ago, beside its name
    And its view shows that person, and its videos one press away

  Scenario: Watch a detection
    Given Frigate has the video of a person at "Front door"
    When I open its detections and press the last one
    Then its video plays in place of the live picture
    When I go back to the controls
    Then the live picture plays again

  Scenario: Make my own dashboard
    When I add the camera "Front door"
    And Frigate sees a person in front of it
    And I add the Easy Cameras card to my dashboard, for "Front door"
    Then I can watch it, turn it, and see its detections

  Scenario: A camera that Frigate has stops answering
    When I add the camera "Front door"
    And Frigate sees a person in front of it
    And I switch the camera off
    Then the Cameras page says that "Front door" does not answer
    And its view still shows the last person seen

  Scenario: Stop recording
    When I add the camera "Front door"
    And I switch its recording off, in its view
    Then Frigate no longer records "Front door"
    And Frigate no longer looks for people on "Front door"
    And the Cameras page still shows its picture, and says that "Front door" is not recorded

  Scenario: Switch recording while Frigate does not answer
    When I add the camera "Front door"
    And Frigate does not answer
    And I switch its recording off, in its view
    Then I am told that Frigate did not change the recording

  Scenario: Add again a camera whose recording was stopped
    When I add the camera "Front door"
    And I switch its recording off, in its view
    And I remove "Front door"
    And I add the camera "Front door"
    Then Frigate records "Front door" when it sees a person, and keeps a photo

  Scenario: A camera sent to Frigate before
    Given Frigate has "Front door" from Easy Cameras, without recording
    Then the Cameras page says that "Front door" is not recorded
    When I switch it on
    Then Frigate records "Front door" when it sees a person
    And I am told to restart Frigate to keep photos of people

  Scenario: A camera sent to Frigate before, and someone who is not an administrator
    Given Frigate has "Front door" from Easy Cameras, without recording
    When someone who is not an administrator switches its recording on
    Then they are told that an administrator must do it once

  Scenario: Start an automation when a person is seen
    When I add the camera "Front door"
    Then I can start an automation with "A person is seen", for "Front door"
