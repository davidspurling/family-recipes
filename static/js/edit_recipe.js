$(document).ready(function () {

   // A line as a section heading ("Frosting") or an ordinary line
   function setHeading(entry, on) {
      entry.toggleClass('is-heading', on);
      entry.find('.heading-flag').val(on ? '1' : '0');
      entry.find('.btn-heading').attr('aria-pressed', on ? 'true' : 'false');
      var field = entry.find('input.form-control, textarea').first();
      field.attr('placeholder', on ? 'Section name, e.g. Frosting' : field.data('placeholder'));
      return field;
   }

   // A blank copy of a line, put after it
   function blankLineAfter(entry) {
      var copy = entry.clone().insertAfter(entry);
      copy.find('input.form-control, textarea').val('');
      setHeading(copy, false);
      return copy;
   }

   /* Add button for both Ingredients and Directions: a new line below */
   $(document).on('click', '.btn-add', function (e) {
      e.preventDefault();
      blankLineAfter($(this).closest('.entry')).find('input.form-control, textarea').first().focus();

   /* Remove button (the last line is kept, emptied) */
   }).on('click', '.btn-remove', function (e) {
      e.preventDefault();
      var entry = $(this).closest('.entry');
      if (entry.siblings('.entry').length) {
         entry.remove();
      } else {
         entry.find('input.form-control, textarea').val('');
         setHeading(entry, false);
      }

   /* Heading button: turn a line into a section heading, or back */
   }).on('click', '.btn-heading', function (e) {
      e.preventDefault();
      var entry = $(this).closest('.entry');
      setHeading(entry, !entry.hasClass('is-heading')).focus();

   /* Enter in a line adds a new line below and moves to it, like a list in a
      word processor - instead of saving the half-typed recipe */
   }).on('keydown', '.entry .form-control', function (e) {
      if (e.key !== 'Enter' || e.isComposing) {
         return;
      }
      e.preventDefault();
      blankLineAfter($(this).closest('.entry')).find('input.form-control, textarea').first().focus();
   });

   /* Enter in the recipe name doesn't save either: only the Save button does */
   $('#recipe_name').on('keydown', function (e) {
      if (e.key === 'Enter') {
         e.preventDefault();
      }
   });

});
